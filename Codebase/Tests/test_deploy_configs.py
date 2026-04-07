"""Tests for deploy_configs module — subprocess calls are mocked."""

import subprocess
from pathlib import Path

from Codebase.deploy_configs import get_nginx_substate, start_nginx, reload_or_start_nginx


# ── get_nginx_substate ───────────────────────────────────────────────


def test_substate_running(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="SubState=running\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert get_nginx_substate() == "running"


def test_substate_dead(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="SubState=dead\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert get_nginx_substate() == "dead"


def test_substate_unknown_output(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert get_nginx_substate() == "unknown"


# ── start_nginx ──────────────────────────────────────────────────────


def test_start_nginx_calls_systemctl(monkeypatch, capsys):
    captured = []

    def fake_run(cmd, **kwargs):
        captured.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    start_nginx()

    assert any("start" in c and "nginx" in c for c in captured)
    assert "started successfully" in capsys.readouterr().out


def test_start_nginx_handles_failure(monkeypatch, capsys):
    def fake_run(cmd, **kwargs):
        if kwargs.get("check"):
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    start_nginx()

    assert "Failed to start" in capsys.readouterr().out


# ── reload_or_start_nginx ───────────────────────────────────────────


def test_reload_when_running(monkeypatch, capsys):
    actions = []

    def fake_run(cmd, **kwargs):
        if "show" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="SubState=running\n", stderr="")
        actions.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    reload_or_start_nginx()

    assert any("reload" in c for c in actions)
    output = capsys.readouterr().out
    assert "Reloading" in output


def test_start_when_stopped(monkeypatch, capsys):
    actions = []

    def fake_run(cmd, **kwargs):
        if "show" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="SubState=dead\n", stderr="")
        actions.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    reload_or_start_nginx()

    assert any("start" in c for c in actions)
    output = capsys.readouterr().out
    assert "not running" in output
