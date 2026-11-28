"""route_rules.site_problems: what build_nginx refuses (no vhost, said out loud) instead of
rendering a site that would quietly do less than its sites.json says."""
import sys
import unittest
from pathlib import Path

# stdlib-only: ci-test.sh runs this from Codebase/Tests without pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from Codebase.route_rules import site_problems  # noqa: E402


def site(*routes, ssl=True):
    return {"domain": "app.example.com", "enable_ssl": ssl, "routes": list(routes)}


class SiteProblems(unittest.TestCase):
    def test_a_plain_site_has_none(self):
        self.assertEqual(site_problems(site(
            {"location": "/", "type": "proxy", "target": "http://192.0.2.10"},
            {"location": "/files", "type": "host", "target": "/var/www/files"},
            {"location": "/old", "type": "redirect", "target": "https://example.org"})), [])

    def test_a_sign_in_gate_over_plain_http_is_refused(self):
        got = site_problems(site({"location": "/admin", "type": "proxy",
                                  "target": "http://192.0.2.10", "auth_min": "member"}, ssl=False))
        self.assertEqual(len(got), 1)
        self.assertIn("auth_min on a site without enable_ssl", got[0])
        self.assertIn("/admin", got[0])

    def test_the_same_gate_over_https_is_fine(self):
        self.assertEqual(site_problems(site({"location": "/admin", "type": "proxy",
                                             "target": "http://192.0.2.10",
                                             "auth_min": "member"})), [])

    def test_address_gates_over_http_are_fine(self):
        """internal / vpn_only work over plain HTTP: the HTTP template renders them."""
        self.assertEqual(site_problems(site(
            {"location": "/", "type": "proxy", "target": "http://192.0.2.10", "internal": True},
            {"location": "/ops", "type": "proxy", "target": "http://192.0.2.10", "vpn_only": True},
            ssl=False)), [])

    def test_a_gate_on_a_redirect_route_is_refused(self):
        for key, value in (("internal", True), ("vpn_only", True), ("auth_min", "member")):
            got = site_problems(site({"location": "/old", "type": "redirect",
                                      "target": "https://example.org", key: value}))
            self.assertTrue(any("redirect route would never run" in g for g in got), (key, got))

    def test_bad_targets_and_types_are_refused(self):
        cases = [
            {"location": "/", "type": "banana", "target": "http://x"},
            {"location": "/", "type": "host", "target": "var/www"},
            {"location": "/", "type": "host", "target": "/var/www; return 200"},
            {"location": "/", "type": "host"},
            {"location": "/", "type": "redirect", "target": "example.org"},
        ]
        for route in cases:
            self.assertTrue(site_problems(site(route)), route)


if __name__ == "__main__":
    unittest.main()
