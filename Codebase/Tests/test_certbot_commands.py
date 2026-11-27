"""Tests for ssl_manager certbot command construction (dns01 / http01)."""

import subprocess
from pathlib import Path

from Codebase.ssl_manager import run_certbot_dns01, run_certbot_http01


def _capture_cmd(monkeypatch):
    """Monkeypatch subprocess.run to capture the command list."""
    captured = []

    def fake_run(cmd, *args, **kwargs):
        captured.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return captured


# ── DNS-01 ───────────────────────────────────────────────────────────


def test_dns01_cloudflare_command(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    site = {"domain": "example.com", "all_domains": ["example.com", "www.example.com"]}
    result = run_certbot_dns01(
        site, email="admin@example.com", provider="cloudflare",
        cert_path=Path("/tmp/certs"), test_mode=True,
    )

    assert result is True
    cmd = captured[0]
    assert "certbot" in cmd
    assert "--dns-cloudflare" in cmd
    assert "--dry-run" in cmd
    assert "-d" in cmd
    idx = cmd.index("-d")
    assert cmd[idx + 1] == "example.com"
    assert "--email" in cmd
    assert "admin@example.com" in cmd


def test_dns01_porkbun_command(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    site = {"domain": "test.com", "all_domains": ["test.com"]}
    run_certbot_dns01(
        site, email="a@example.com", provider="porkbun",
        cert_path=Path("/tmp/certs"), test_mode=False,
    )

    cmd = captured[0]
    assert "--dns-porkbun" in cmd
    assert "--dry-run" not in cmd


def test_dns01_wildcard_adds_star_domain(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    site = {"domain": "wild.com", "all_domains": ["wild.com"]}
    run_certbot_dns01(
        site, email="a@example.com", provider="cloudflare",
        cert_path=Path("/tmp/certs"), wildcard=True, test_mode=True,
    )

    cmd = captured[0]
    assert "*.wild.com" in cmd


def test_dns01_unsupported_provider(monkeypatch, capsys):
    _capture_cmd(monkeypatch)

    site = {"domain": "x.com", "all_domains": ["x.com"]}
    result = run_certbot_dns01(
        site, email="a@example.com", provider="route53",
        cert_path=Path("/tmp/certs"),
    )

    assert result is False
    assert "Unsupported" in capsys.readouterr().out


def test_dns01_config_and_work_dirs(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    cert_path = Path("/tmp/my-certs")
    site = {"domain": "d.com", "all_domains": ["d.com"]}
    run_certbot_dns01(
        site, email="a@example.com", provider="cloudflare",
        cert_path=cert_path, test_mode=True,
    )

    cmd = captured[0]
    assert "--config-dir" in cmd
    assert str(cert_path) in cmd
    assert "--work-dir" in cmd
    assert str(cert_path / "work") in cmd
    assert "--logs-dir" in cmd
    assert str(cert_path / "logs") in cmd


# ── HTTP-01 ──────────────────────────────────────────────────────────


def test_http01_command(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    site = {"domain": "http.example.com", "all_domains": ["http.example.com", "www.http.example.com"]}
    result = run_certbot_http01(site, email="http-admin@example.com", cert_path=Path("/tmp/certs"), test_mode=True)

    assert result is True
    cmd = captured[0]
    assert "certbot" in cmd
    assert "--standalone" in cmd
    assert "--dry-run" in cmd
    assert "-d" in cmd
    assert "http.example.com" in cmd
    assert "www.http.example.com" in cmd


def test_http01_no_dry_run_in_live_mode(monkeypatch):
    captured = _capture_cmd(monkeypatch)

    site = {"domain": "live.com", "all_domains": ["live.com"]}
    run_certbot_http01(site, email="a@example.com", cert_path=Path("/tmp/certs"), test_mode=False)

    cmd = captured[0]
    assert "--dry-run" not in cmd


def test_http01_returns_false_on_failure(monkeypatch):
    def fake_run(cmd, *args, **kwargs):
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    site = {"domain": "fail.com", "all_domains": ["fail.com"]}
    result = run_certbot_http01(site, email="a@example.com", cert_path=Path("/tmp/certs"))
    assert result is False
