"""Tests for ssl_manager.reload_nginx()."""

import subprocess

from Codebase.ssl_manager import reload_nginx


def test_reload_success(monkeypatch, capsys):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    reload_nginx()

    # Should call nginx -t then systemctl reload nginx
    assert any("nginx" in c and "-t" in c for c in calls)
    assert any("reload" in c and "nginx" in c for c in calls)
    assert "reloaded successfully" in capsys.readouterr().out


def test_reload_fails_on_config_test(monkeypatch, capsys):
    def fake_run(cmd, **kwargs):
        if "-t" in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    reload_nginx()

    assert "Failed to reload" in capsys.readouterr().out


def test_reload_fails_on_systemctl(monkeypatch, capsys):
    def fake_run(cmd, **kwargs):
        if "reload" in cmd:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    reload_nginx()

    assert "Failed to reload" in capsys.readouterr().out
