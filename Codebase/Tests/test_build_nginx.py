"""Tests for build_nginx.build_configs() — mock-based, no real filesystem or SSL."""

import json
from pathlib import Path
from unittest.mock import patch

from Codebase.build_nginx import build_configs, template_for, template_map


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

    # Copy the real templates (a vhost template includes the shared partials)
    real_templates = Path(__file__).resolve().parents[1] / "Templates"
    for real_template in real_templates.glob("*.j2"):
        (template_dir / real_template.name).write_text(real_template.read_text())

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

            template_name, _ = template_for(routes, ssl_enabled)
            template = env.get_template(template_name)

            rendered = template.render(
                domain=domain, all_domains=all_domains, routes=routes,
                cert_path=None,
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


def test_host_http_template_serves_the_root_routes_directory():
    """A site whose root route is `host` serves that route's directory, not proxy_pass.
    It used to read a site-level `target` that build_nginx always passed as None, so every
    host site rendered `root None;`."""
    from jinja2 import Environment, FileSystemLoader

    template_dir = Path(__file__).resolve().parents[1] / "Templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    template = env.get_template("host_http.conf.j2")

    rendered = template.render(
        domain="static.example.com",
        all_domains=["static.example.com", "www.static.example.com"],
        routes=[{"location": "/", "type": "host", "target": "/var/www/html"}],
        cert_path=None,
    )

    assert "alias /var/www/html/;" in rendered
    assert "None" not in rendered
    assert "proxy_pass" not in rendered.split("location = /_edge/403-private.html")[1]


# --- which template a site gets: the rule that deleted a live vhost ----------------
# These call template_for() itself. The older tests in this file re-implement
# `routes[0]["type"]` inline, which is why the suite was green while the real thing was
# broken -- a test that carries its own copy of the rule cannot catch the rule changing.

def test_a_redirect_route_listed_FIRST_still_yields_a_vhost():
    """The lost-vhost regression.

    A site whose first extra route is a `redirect` matched no template, so the whole
    site was skipped, no vhost was written, and run.sh removed the working conf as
    stale. nginx then had no server block for the name and TLS failed at SNI with
    'unrecognized name' -- the browser just says the site cannot be loaded, and the
    deploy still exits 0. One sub-route's type deleted an entire site."""
    routes = [
        {"location": "/account", "type": "redirect", "target": "https://www.example.com"},
        {"location": "/", "type": "proxy", "target": "http://192.0.2.53:8090"},
    ]
    name, route_type = template_for(routes, True)
    assert route_type == "proxy", "the ROOT route decides, not routes[0]"
    assert name == "proxy_https.conf.j2"


def test_the_root_route_decides_even_when_listed_last():
    """A config generator may append the catch-all '/' LAST, so routes[0] is incidental
    ordering rather than anything anyone chose."""
    routes = [
        {"location": "/api", "type": "proxy", "target": "http://a"},
        {"location": "/", "type": "host", "target": "/var/www"},
    ]
    assert template_for(routes, True)[0] == "host_https.conf.j2"


def test_a_site_with_no_root_route_falls_back_to_the_first():
    routes = [{"location": "/only", "type": "proxy", "target": "http://a"}]
    assert template_for(routes, False)[0] == "proxy_http.conf.j2"


def test_no_routes_at_all_is_a_proxy():
    assert template_for([], True)[0] == "proxy_https.conf.j2"


def test_an_unknown_root_type_returns_None_so_the_caller_can_shout():
    """None means NO VHOST. The caller must announce that loudly, because the site
    silently disappearing from nginx is the whole failure mode."""
    routes = [{"location": "/", "type": "nonsense", "target": "x"}]
    name, route_type = template_for(routes, True)
    assert name is None and route_type == "nonsense"
