"""Codebase/upgrade_map.py: $connection_upgrade, which every proxied location sends as
`Connection`, is declared exactly once. A stock Debian nginx.conf declares no such map,
so the first rendered vhost failed `nginx -t` ("unknown connection_upgrade variable")."""
import tempfile
import sys
import unittest
from pathlib import Path

# stdlib-only: ci-test.sh runs this from Codebase/Tests without pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from Codebase import upgrade_map  # noqa: E402


class UpgradeMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.nginx = Path(self.tmp.name) / "nginx"
        (self.nginx / "conf.d").mkdir(parents=True)
        (self.nginx / "nginx.conf").write_text("http {\n    include conf.d/*.conf;\n}\n")
        self.dropin = self.nginx / "conf.d" / upgrade_map.DROPIN_NAME

    def test_it_is_installed_on_a_stock_nginx_conf(self):
        self.assertTrue(upgrade_map.install(self.nginx))
        text = self.dropin.read_text()
        self.assertIn("map $http_upgrade $connection_upgrade {", text)
        self.assertIn("default upgrade;", text)

    def test_an_nginx_conf_that_declares_it_keeps_its_own(self):
        self.dropin.write_text(upgrade_map.upgrade_map_conf())
        (self.nginx / "nginx.conf").write_text(
            "http {\n  map $http_upgrade $connection_upgrade { default upgrade; '' close; }\n}\n")
        self.assertTrue(upgrade_map.install(self.nginx))
        self.assertFalse(self.dropin.exists(), "a second declaration fails nginx -t")

    def test_another_drop_in_counts_too_and_comments_do_not(self):
        other = self.nginx / "conf.d" / "50-mine.conf"
        other.write_text("# map $http_upgrade $connection_upgrade {}\n")
        self.assertTrue(upgrade_map.install(self.nginx))
        self.assertTrue(self.dropin.exists())
        other.write_text("map $http_upgrade $connection_upgrade { default upgrade; }\n")
        self.assertTrue(upgrade_map.install(self.nginx))
        self.assertFalse(self.dropin.exists())

    def test_no_conf_d_is_a_warning_not_a_crash(self):
        self.assertFalse(upgrade_map.install(Path(self.tmp.name) / "nowhere"))


if __name__ == "__main__":
    unittest.main()
