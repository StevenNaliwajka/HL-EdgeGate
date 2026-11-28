"""A refusal must not advise something that cannot work.

A file share at /files has no login of any kind. Its 403 came from the route's address allowlist, but the
single shared 403 page offered a "Sign in" button, so the only thing anyone who was not
on the VPN ever saw was a sign-in prompt for a service with no accounts: press it, sign
in, come back, get the same page.

Two pages now, chosen by whether the route has a role gate at all. These tests call the
rule directly (stdlib only, no jinja2 needed) and then, where jinja2 is available, check
that the rendered vhost really carries what the rule decided.
"""
import unittest
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "Codebase" / "Static"
TEMPLATES = ROOT / "Codebase" / "Templates"

# Imported by path: Codebase/route_rules.py is deliberately stdlib-only, and going
# through the package would drag in jinja2 with it.
_spec = importlib.util.spec_from_file_location(
    "route_rules", ROOT / "Codebase" / "route_rules.py")
route_rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(route_rules)


class TheRule(unittest.TestCase):
    def test_a_route_with_a_role_gate_offers_signin(self):
        self.assertEqual(
            route_rules.error_page_403({"location": "/reports", "internal": True,
                                        "auth_min": "org:reports"}),
            "403.html")

    def test_a_route_gated_only_by_address_does_not(self):
        for route in ({"location": "/files", "internal": True},
                      {"location": "/files", "internal": True, "vpn_only": True},
                      {"location": "/claude"},
                      {}):
            self.assertEqual(route_rules.error_page_403(route), "403-private.html",
                             "route %r has no auth_min, so signing in cannot help" % route)

    def test_annotate_stamps_every_route(self):
        routes = [{"location": "/files"}, {"location": "/reports", "auth_min": "org:reports"}]
        route_rules.annotate_routes(routes)
        self.assertEqual([r["error_page_403"] for r in routes],
                         ["403-private.html", "403.html"])


class ThePages(unittest.TestCase):
    def test_both_pages_ship(self):
        for name in ("403.html", "403-private.html"):
            self.assertTrue((STATIC / name).is_file(),
                            "%s is missing; install_error_pages copies Static/*.html" % name)

    def test_the_address_page_offers_no_signin(self):
        html = (STATIC / "403-private.html").read_text()
        body = html[html.index("<body"):]
        self.assertNotIn('href="/account"', body,
                         "the address-denial page links to sign-in, the loop this exists to end")
        self.assertNotIn("Sign in", body)
        self.assertIn('href="/"', body, "it still needs a way back to the homepage")

    def test_the_role_gated_page_still_offers_signin(self):
        body = (STATIC / "403.html").read_text()
        self.assertIn('href="/account"', body)
        self.assertIn("Sign in", body)

    def test_the_pages_are_self_contained(self):
        """No external asset: the page is shown precisely when the upstream is refusing
        or unreachable, so anything it has to fetch would be fetched from there."""
        for name in ("403.html", "403-private.html"):
            html = (STATIC / name).read_text()
            for bad in ("<script", "src=\"http", "href=\"http", "@import"):
                self.assertNotIn(bad, html, "%s pulls in %s" % (name, bad))


class TheRenderedVhost(unittest.TestCase):
    """The end of the chain: what nginx is actually handed."""

    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here; the rule tests above still ran")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, routes):
        route_rules.annotate_routes(routes)
        return self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=routes, cert_path="/fake/cert")

    def test_each_route_gets_the_page_the_rule_chose(self):
        out = self.render([{"location": "/files", "type": "proxy",
                            "target": "http://198.51.100.25:8092", "internal": True}])
        self.assertIn("error_page 403 /_edge/403-private.html;", out)
        self.assertNotIn("error_page 403 /_edge/403.html;", out)

        out = self.render([{"location": "/reports", "type": "proxy",
                            "target": "http://198.51.100.27:8093", "internal": True,
                            "auth_min": "org:reports"}])
        self.assertIn("error_page 403 /_edge/403.html;", out)
        self.assertNotIn("error_page 403 /_edge/403-private.html;", out)

    def test_both_error_page_locations_are_served(self):
        out = self.render([{"location": "/files", "type": "proxy",
                            "target": "http://x", "internal": True}])
        for name in ("403.html", "403-private.html"):
            self.assertIn("location = /_edge/%s {" % name, out)
            self.assertIn("try_files /%s =403;" % name, out)

    def test_an_unannotated_route_falls_back_to_the_safe_page(self):
        """If some future caller renders without annotate_routes, the page that never
        misleads is the one to default to."""
        out = self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=[{"location": "/x", "type": "proxy", "target": "http://x"}],
            cert_path="/fake/cert")
        self.assertIn("error_page 403 /_edge/403-private.html;", out)


if __name__ == "__main__":
    unittest.main()
