"""An existing certificate must not send the deploy to certbot.

certbot --config-dir <cert_path> writes live/<domain>/fullchain.pem. The check used to
look at live/fullchain.pem, so every site re-ran certbot on every deploy."""
from pathlib import Path

import Codebase.ssl_manager as sm


def _site():
    return {"domain": "example.com", "all_domains": ["example.com", "www.example.com"],
            "enable_ssl": True, "cert_plugin": "dns-01", "dns_provider": "cloudflare",
            "cert_email": "a@example.com"}


def _certbot_spy(monkeypatch):
    calls = []
    monkeypatch.setattr(sm, "run_certbot_dns01", lambda *a, **k: calls.append(a) or True)
    monkeypatch.setattr(sm, "symlink_cert_to_letsencrypt", lambda *a, **k: None)
    monkeypatch.setattr(sm, "reload_nginx", lambda *a, **k: None)
    return calls


def _write(d: Path, days=90):
    """A REAL self-signed certificate valid for `days`, so expires_within() runs
    openssl against something it can parse."""
    import subprocess
    d.mkdir(parents=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(d / "privkey.pem"), "-out", str(d / "fullchain.pem"),
                    "-days", str(days), "-subj", "/CN=example.com"],
                   check=True, capture_output=True)


def test_certbot_layout_is_recognised(tmp_path, monkeypatch):
    calls = _certbot_spy(monkeypatch)
    _write(tmp_path / "live" / "example.com")
    sm.get_certificate_if_needed(_site(), tmp_path)
    assert calls == []


def test_flat_layout_still_recognised(tmp_path, monkeypatch):
    calls = _certbot_spy(monkeypatch)
    _write(tmp_path / "live")
    sm.get_certificate_if_needed(_site(), tmp_path)
    assert calls == []


def test_missing_cert_still_requests_one(tmp_path, monkeypatch):
    calls = _certbot_spy(monkeypatch)
    (tmp_path / "live").mkdir()
    sm.get_certificate_if_needed(_site(), tmp_path)
    assert len(calls) == 1


def test_a_cert_inside_the_renewal_window_goes_to_certbot(tmp_path, monkeypatch):
    """The per-site --config-dir is invisible to `certbot renew`, so this call IS the
    renewal. Skipping it for any existing cert would let every cert expire."""
    calls = _certbot_spy(monkeypatch)
    _write(tmp_path / "live" / "example.com", days=20)
    sm.get_certificate_if_needed(_site(), tmp_path)
    assert len(calls) == 1


def test_an_unreadable_cert_goes_to_certbot(tmp_path, monkeypatch):
    calls = _certbot_spy(monkeypatch)
    d = tmp_path / "live" / "example.com"
    d.mkdir(parents=True)
    (d / "fullchain.pem").write_text("not a certificate")
    (d / "privkey.pem").write_text("x")
    sm.get_certificate_if_needed(_site(), tmp_path)
    assert len(calls) == 1


def test_certbot_is_pinned_to_the_served_lineage(tmp_path, monkeypatch):
    """Both certbot paths must name the lineage nginx reads, or a changed name set
    (dropping the www. twin of a subdomain) forks a -0001 lineage and the served cert never renews."""
    seen = []
    monkeypatch.setattr(sm.subprocess, "run",
                        lambda cmd, *a, **k: seen.append(cmd) or type("R", (), {"returncode": 0})())
    creds = tmp_path / "cloudflare.ini"
    creds.write_text("x")
    monkeypatch.setattr(sm, "CONFIG_DIR", tmp_path)
    site = {"domain": "git.example.com", "all_domains": ["git.example.com"],
            "cert_email": "a@example.com"}
    sm.run_certbot_dns01(site, "a@example.com", "cloudflare", tmp_path / "c")
    sm.run_certbot_http01(site, "a@example.com", tmp_path / "c")
    assert len(seen) == 2
    for cmd in seen:
        i = cmd.index("--cert-name")
        assert cmd[i + 1] == "git.example.com"
