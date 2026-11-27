"""Two gates as an OR, and the IdP the role gate asks.

Both of these are rules you cannot see by reading a config: a missing `satisfy any`
turns "the tunnel or a collaborator" into "the tunnel AND a collaborator", which locks
out every collaborator who has no peer config; and an auth_request pointed at the other
tier's IdP does not fail, it HANGS, because the dev edge cannot route to the prod tier.

So the rule is called directly, and then the real template is rendered and read.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "Codebase" / "Templates"

_spec = importlib.util.spec_from_file_location(
    "route_rules", ROOT / "Codebase" / "route_rules.py")
route_rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(route_rules)


class TheRule(unittest.TestCase):
    def test_both_gates_present_means_or(self):
        for addr in ({"vpn_only": True}, {"internal": True}):
            route = dict(addr, satisfy_any=True, auth_min="org:drop", location="/drop")
            self.assertEqual(route_rules.satisfy_mode(route), "any", route)

    def test_one_gate_alone_is_never_stamped(self):
        """`satisfy any` with a single gate does nothing in nginx, so a config carrying
        it would imply a second gate that was never configured."""
        self.assertIsNone(route_rules.satisfy_mode(
            {"satisfy_any": True, "auth_min": "org:drop"}))
        self.assertIsNone(route_rules.satisfy_mode(
            {"satisfy_any": True, "vpn_only": True}))

    def test_a_route_that_did_not_ask_stays_an_and(self):
        self.assertIsNone(route_rules.satisfy_mode(
            {"auth_min": "org:drop", "vpn_only": True}))
        self.assertIsNone(route_rules.satisfy_mode({}))

    def test_annotate_stamps_it(self):
        routes = [{"location": "/me", "vpn_only": True},
                  {"location": "/drop", "vpn_only": True, "auth_min": "org:drop",
                   "satisfy_any": True}]
        route_rules.annotate_routes(routes)
        self.assertEqual([r["satisfy"] for r in routes], [None, "any"])


class TheRenderedVhost(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here; the rule tests above still ran")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, routes, **kw):
        route_rules.annotate_routes(routes)
        for r in routes:
            r.setdefault("type", "proxy")
            r.setdefault("target", "http://192.0.2.54:8107")
        return self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=routes, cert_path="/fake/cert", internal=False, **kw)

    def _block(self, out, location):
        start = out.index("location %s {" % location)
        return out[start:out.index("\n    }", start)]

    def test_an_or_route_carries_satisfy_any_with_both_gates(self):
        out = self.render([{"location": "/drop", "vpn_only": True, "auth_min": "org:drop",
                            "satisfy_any": True,
                            "vpn_allow": ["10.8.0.0/24", "192.0.2.61"]}])
        block = self._block(out, "/drop")
        self.assertIn("satisfy any;", block)
        self.assertIn("allow 10.8.0.0/24;", block)
        self.assertIn("deny all;", block)
        self.assertIn("auth_request /_auth_org_drop;", block)
        self.assertIn("error_page 401 = @signin;", block)

    def test_an_and_route_has_no_satisfy_directive(self):
        """The default. A route that did not ask for an OR must keep requiring both, or
        every existing gated route on the estate silently loosens."""
        out = self.render([{"location": "/me", "vpn_only": True, "auth_min": "org:drop"}])
        self.assertNotIn("satisfy", self._block(out, "/me"))

    def test_a_plain_route_has_no_satisfy_directive(self):
        out = self.render([{"location": "/blog"}])
        self.assertNotIn("satisfy", self._block(out, "/blog"))

    def test_an_or_route_still_gets_the_signin_403_page(self):
        """Because on this route signing in genuinely can help."""
        out = self.render([{"location": "/drop", "vpn_only": True, "auth_min": "org:drop",
                            "satisfy_any": True}])
        self.assertIn("error_page 403 /_edge/403.html;", self._block(out, "/drop"))


class TheAccountsUpstream(unittest.TestCase):
    """Which IdP the /_auth_* subrequests (role and org gates) ask."""

    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, **kw):
        routes = route_rules.annotate_routes(
            [{"location": "/drop", "type": "proxy", "target": "http://192.0.2.54:8107",
              "auth_min": "org:drop"}])
        return self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=routes, cert_path="/fake/cert", internal=False, **kw)

    def test_the_tier_value_reaches_all_three_gates(self):
        out = self.render(accounts_upstream="192.0.2.18:8087")
        # The three gate locations are column-aligned in the template, so compare on
        # collapsed whitespace rather than on the padding.
        flat = " ".join(out.split())
        for role in ("member", "mgmt"):
            self.assertIn("location = /_auth_%s { internal; proxy_pass "
                          "http://192.0.2.18:8087/account/api/verify?min=%s" % (role, role),
                          flat)
        self.assertIn("location = /_auth_org_drop { internal; proxy_pass "
                      "http://192.0.2.18:8087/account/api/verify?min=member&service=drop",
                      flat)
        self.assertNotIn("proxy_pass http://127.0.0.1:8087", out,
                         "a set value must replace the default in every gate: an edge "
                         "that cannot route to the default hangs rather than failing")

    def test_an_absent_value_renders_the_default(self):
        """A sites.json without the key gets the default, never an empty upstream."""
        out = self.render()
        self.assertIn("http://127.0.0.1:8087/account/api/verify?min=member&service=drop", out)
        self.assertNotIn("http:///account", out)

    def test_an_empty_value_does_not_render_an_empty_upstream(self):
        out = self.render(accounts_upstream="")
        self.assertIn("http://127.0.0.1:8087/account/api/verify?min=member&service=drop", out)


if __name__ == "__main__":
    unittest.main()
