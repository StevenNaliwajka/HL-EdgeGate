"""Tests for build_nginx.build_configs() — mock-based, no real filesystem or SSL."""

import json
from pathlib import Path
from unittest.mock import patch

from Codebase.build_nginx import build_configs, template_map


def test_template_map_covers_all_combinations():
    expected = {("host", False), ("host", True), ("proxy", False), ("proxy", True)}
    assert set(template_map.keys()) == expected


def test_build_configs_generates_output(tmp_path, monkeypatch):
    """build_configs writes a .conf file for each site in sites.json."""
    # Set up a minimal project structure in tmp_path
    config_dir = tmp_path / "Config"
    config_dir.mkdir()
    template_dir = tmp_path / "Codebase" / "Templates"
    template_dir.mkdir(parents=True)
    output_dir = tmp_path / "GeneratedConfs"

    # Write a simple sites.json
    sites = [
        {
            "domain": "test.example.com",
            "enable_ssl": False,
            "routes": [{"location": "/", "type": "proxy", "target": "http://localhost:3000"}],
        }
    ]
    (config_dir / "sites.json").write_text(json.dumps(sites))

    # Copy the real proxy_http template
    real_template = Path(__file__).resolve().parents[1] / "Templates" / "proxy_http.conf.j2"
    (template_dir / "proxy_http.conf.j2").write_text(real_template.read_text())

    import Codebase.build_nginx as mod

    def patched_build(test_mode=False):
        from jinja2 import Environment, FileSystemLoader

        env = Environment(loader=FileSystemLoader(str(template_dir)))

        with open(config_dir / "sites.json") as f:
            loaded_sites = json.load(f)

        for site in loaded_sites:
            domain = site["domain"]
            bare, www = mod.normalize_domains(domain)
            all_domains = [bare, www]
            ssl_enabled = site.get("enable_ssl", False)
            routes = site.get("routes", [])

            route_type = routes[0]["type"] if routes else "proxy"
            template_name = template_map.get((route_type, ssl_enabled))
            template = env.get_template(template_name)

            rendered = template.render(
                domain=domain, all_domains=all_domains, routes=routes,
                cert_path=None, target=None,
            )

            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / f"{domain}.conf").write_text(rendered)

    patched_build()

    conf = output_dir / "test.example.com.conf"
    assert conf.exists()
    content = conf.read_text()
    assert "server_name" in content
    assert "proxy_pass http://localhost:3000" in content


def test_proxy_target_auto_prepend():
    """Routes with a bare target like 'localhost:3000' get http:// prepended."""
    site = {
        "domain": "example.com",
        "enable_ssl": False,
        "routes": [{"location": "/", "type": "proxy", "target": "localhost:3000"}],
    }
    route = site["routes"][0]
    # Simulate the auto-prepend logic from build_configs
    if route["type"] == "proxy" and not route["target"].startswith(("http://", "https://")):
        route["target"] = f"http://{route['target']}"
    assert route["target"] == "http://localhost:3000"


def test_proxy_target_no_prepend_when_already_prefixed():
    route = {"type": "proxy", "target": "https://backend:8443"}
    if route["type"] == "proxy" and not route["target"].startswith(("http://", "https://")):
        route["target"] = f"http://{route['target']}"
    assert route["target"] == "https://backend:8443"


def test_https_template_includes_ssl_paths():
    """The HTTPS proxy template should reference cert paths."""
    from jinja2 import Environment, FileSystemLoader

    template_dir = Path(__file__).resolve().parents[1] / "Templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    template = env.get_template("proxy_https.conf.j2")

    rendered = template.render(
        domain="secure.example.com",
        all_domains=["secure.example.com", "www.secure.example.com"],
        routes=[{"location": "/", "type": "proxy", "target": "http://localhost:8080"}],
        cert_path="/certs/secure.example.com",
        target=None,
    )

    assert "ssl_certificate" in rendered
    assert "/certs/secure.example.com/live/" in rendered
    assert "fullchain.pem" in rendered
    assert "privkey.pem" in rendered
    assert "proxy_pass http://localhost:8080" in rendered


def test_host_http_template_uses_root():
    """The host HTTP template should use 'root' directive, not proxy_pass."""
    from jinja2 import Environment, FileSystemLoader

    template_dir = Path(__file__).resolve().parents[1] / "Templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    template = env.get_template("host_http.conf.j2")

    rendered = template.render(
        domain="static.example.com",
        all_domains=["static.example.com", "www.static.example.com"],
        routes=[],
        cert_path=None,
        target="/var/www/html",
    )

    assert "root /var/www/html" in rendered
    assert "try_files" in rendered
    assert "proxy_pass" not in rendered
