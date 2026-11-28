"""Per-user VPN peers (`vpn_user_range`, here 10.8.0.128/25) are NOT the LAN.

If anyone can issue themselves a peer from that range, an internal vhost must deny the
block BEFORE the 10.8.0.0/24 allow (nginx takes the first match), and only a route that
sets `vpn_users` lets it back in. Rendered and read, not asserted from
the config, because the order of two lines is the whole rule.
"""
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[2] / "Codebase" / "Templates"
RANGE = "10.8.0.128/25"


class Segmented(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 not installed")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, routes, internal, **kw):
        kw.setdefault("vpn_allow", ["10.8.0.0/24"])
        kw.setdefault("vpn_user_range", RANGE)
        for r in routes:
            r.setdefault("type", "proxy")
            r.setdefault("target", "http://192.0.2.53:8095")
        return self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "example.com"],
            routes=routes, cert_path="/fake", internal=internal, **kw)

    def block(self, out, loc):
        i = out.index("location %s {" % loc)
        return out[i:out.index("\n    }", i)]

    def assertDeniedFirst(self, text):
        self.assertIn("deny %s;" % RANGE, text)
        self.assertLess(text.index("deny %s;" % RANGE), text.index("allow 10.8.0.0/24;"))

    def test_an_internal_vhost_denies_the_block_before_the_vpn_allow(self):
        out = self.render([], internal=True)
        server = out[out.index("listen 443"):out.index("location", out.index("listen 443"))]
        self.assertDeniedFirst(server)

    def test_an_internal_route_denies_it_too(self):
        self.assertDeniedFirst(self.block(self.render([{"location": "/api", "internal": True}], False), "/api"))

    def test_a_vpn_only_route_denies_it_too(self):
        self.assertDeniedFirst(self.block(self.render([{"location": "/ops", "vpn_only": True}], False), "/ops"))

    def test_an_opted_in_route_admits_it(self):
        for flag in ("internal", "vpn_only"):
            b = self.block(self.render([{"location": "/s", flag: True, "vpn_users": True}], False), "/s")
            self.assertNotIn("deny %s;" % RANGE, b, flag)
            self.assertIn("allow 10.8.0.0/24;", b)

    def test_without_a_user_range_nothing_is_denied_before_the_vpn(self):
        out = self.render([{"location": "/api", "internal": True}], True, vpn_user_range=None)
        self.assertNotIn("deny 10.", out)
        self.assertIn("allow 10.8.0.0/24;", self.block(out, "/api"))

    def test_a_public_vhost_has_no_allowlist_at_all(self):
        out = self.render([], internal=False)
        self.assertNotIn(RANGE, out[out.index("listen 443"):out.index("location", out.index("listen 443"))])


if __name__ == "__main__":
    unittest.main()
