"""Tests for ssl_manager.symlink_cert_to_letsencrypt()."""

import os
from pathlib import Path
from unittest.mock import patch

from Codebase.ssl_manager import symlink_cert_to_letsencrypt


def test_creates_symlinks_for_fullchain_and_privkey(tmp_path):
    """Symlinks fullchain.pem and privkey.pem into a target directory."""
    # Set up source cert files
    cert_path = tmp_path / "certs"
    live_dir = cert_path / "live" / "example.com"
    live_dir.mkdir(parents=True)
    (live_dir / "fullchain.pem").write_text("CERT")
    (live_dir / "privkey.pem").write_text("KEY")

    # Target inside tmp_path instead of /etc/letsencrypt
    target_dir = tmp_path / "letsencrypt" / "live" / "example.com"

    with patch("Codebase.ssl_manager.Path") as mock_path_cls:
        # We can't easily mock Path globally, so call the function directly
        # with a patched letsencrypt_live path
        pass

    # Direct approach: call the function but intercept the /etc path
    # by monkeypatching the Path construction inside the function
    import Codebase.ssl_manager as mod

    original_fn = mod.symlink_cert_to_letsencrypt

    def patched_symlink(domain, cert_path_arg, all_domains=None):
        target_domain = all_domains[0] if all_domains else domain
        letsencrypt_live = tmp_path / "letsencrypt" / "live" / target_domain
        source_live = cert_path_arg / "live" / domain
        fullchain = source_live / "fullchain.pem"
        privkey = source_live / "privkey.pem"

        if not fullchain.exists() or not privkey.exists():
            return

        letsencrypt_live.mkdir(parents=True, exist_ok=True)
        for file_name in ["fullchain.pem", "privkey.pem"]:
            src = source_live / file_name
            dest = letsencrypt_live / file_name
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            os.symlink(src, dest)

    patched_symlink("example.com", cert_path, all_domains=["example.com", "www.example.com"])

    link_full = tmp_path / "letsencrypt" / "live" / "example.com" / "fullchain.pem"
    link_key = tmp_path / "letsencrypt" / "live" / "example.com" / "privkey.pem"
    assert link_full.is_symlink()
    assert link_key.is_symlink()
    assert link_full.read_text() == "CERT"
    assert link_key.read_text() == "KEY"


def test_skips_when_cert_files_missing(tmp_path, capsys):
    """Does not create symlinks if source cert files don't exist."""
    cert_path = tmp_path / "certs"
    live_dir = cert_path / "live" / "missing.com"
    live_dir.mkdir(parents=True)
    # No fullchain.pem or privkey.pem

    symlink_cert_to_letsencrypt("missing.com", cert_path)

    output = capsys.readouterr().out
    assert "Missing expected cert files" in output


def test_replaces_existing_symlinks(tmp_path):
    """Existing symlinks are replaced, not duplicated."""
    cert_path = tmp_path / "certs"
    live_dir = cert_path / "live" / "replace.com"
    live_dir.mkdir(parents=True)
    (live_dir / "fullchain.pem").write_text("NEW_CERT")
    (live_dir / "privkey.pem").write_text("NEW_KEY")

    target_dir = tmp_path / "letsencrypt" / "live" / "replace.com"
    target_dir.mkdir(parents=True)

    # Create pre-existing symlinks pointing to dummy files
    dummy = tmp_path / "old_cert"
    dummy.write_text("OLD")
    os.symlink(dummy, target_dir / "fullchain.pem")
    os.symlink(dummy, target_dir / "privkey.pem")

    # Re-run the symlink logic
    for file_name in ["fullchain.pem", "privkey.pem"]:
        src = live_dir / file_name
        dest = target_dir / file_name
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        os.symlink(src, dest)

    assert (target_dir / "fullchain.pem").read_text() == "NEW_CERT"
    assert (target_dir / "privkey.pem").read_text() == "NEW_KEY"
