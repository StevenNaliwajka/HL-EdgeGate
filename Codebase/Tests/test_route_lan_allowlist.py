"""Who an internal route or site admits: the LAN (`lan_allow`) and the VPN (`vpn_allow`).

A /16 can also hold VLANs nobody trusts (guest Wi-Fi, phones, other tenants), so a site
narrows it with `lan_allow`. The real template is rendered and the location block read."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "Codebase" / "Templates"


LAN = ["192.168.10.0/24", "10.20.0.0/24"]
VPN = ["10.8.0.0/24"]
PRIVATE = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]


class RouteAllowlist(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def block(self, route, **kw):
        route = dict({"type": "proxy", "target": "http://192.0.2.17:8093"}, **route)
        out = self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=[route], cert_path="/fake", internal=False, **kw)
        start = out.index("location %s {" % route["location"])
        return out[start:out.index("\n    }", start)]

    def test_by_default_an_internal_route_admits_the_private_ranges(self):
        b = self.block({"location": "/tasks", "internal": True})
        for src in PRIVATE:
            self.assertIn("allow %s;" % src, b)
        self.assertLess(b.index("allow 192.168.0.0/16;"), b.index("deny all;"))

    def test_a_site_narrows_it_to_its_lan_and_vpn(self):
        b = self.block({"location": "/tasks", "internal": True}, lan_allow=LAN, vpn_allow=VPN)
        for src in LAN + VPN:
            self.assertIn("allow %s;" % src, b)
        self.assertNotIn("allow 192.168.0.0/16;", b)
        self.assertLess(b.index("allow 10.8.0.0/24;"), b.index("deny all;"))

    def test_one_host_is_enough(self):
        b = self.block({"location": "/tasks", "internal": True}, lan_allow=["192.0.2.57"])
        self.assertIn("allow 192.0.2.57;", b)
        self.assertNotIn("allow 10.0.0.0/8;", b)

    def test_a_route_can_name_its_own_vpn_sources(self):
        b = self.block({"location": "/admin", "vpn_only": True, "vpn_allow": ["192.0.2.61"]},
                       vpn_allow=VPN)
        self.assertIn("allow 192.0.2.61;", b)
        self.assertNotIn("allow 10.8.0.0/24;", b)
        self.assertIn("deny all;", b)

    def test_a_vpn_only_route_without_any_vpn_admits_nobody(self):
        """No vpn_allow anywhere: fail closed rather than open."""
        b = self.block({"location": "/admin", "vpn_only": True})
        self.assertNotIn("allow ", b)
        self.assertIn("deny all;", b)

    def test_a_public_route_gets_no_allowlist(self):
        self.assertNotIn("allow ", self.block({"location": "/about"}))


class SiteAllowlist(unittest.TestCase):
    """The whole-SITE internal allowlist (`"internal": true`) follows the same lists."""

    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def server(self, internal, **kw):
        out = self.env.get_template("proxy_https.conf.j2").render(
            domain="vault.example.com", all_domains=["vault.example.com"] * 2,
            routes=[{"location": "/", "type": "proxy", "target": "http://192.0.2.6:80"}],
            cert_path="/fake", internal=internal, **kw)
        start = out.index("listen 443")
        return out[start:out.index("location ", start)]

    def test_by_default_an_internal_site_admits_the_private_ranges(self):
        s = self.server(True)
        for src in PRIVATE:
            self.assertIn("allow %s;" % src, s)
        self.assertIn("deny all;", s)

    def test_an_internal_site_admits_its_lan_and_vpn_only(self):
        s = self.server(True, lan_allow=LAN, vpn_allow=VPN)
        for src in LAN + VPN:
            self.assertIn("allow %s;" % src, s)
        self.assertNotIn("allow 192.168.0.0/16;", s)
        self.assertIn("deny all;", s)

    def test_a_public_site_has_no_server_allowlist(self):
        self.assertNotIn("allow ", self.server(False, lan_allow=LAN, vpn_allow=VPN))

