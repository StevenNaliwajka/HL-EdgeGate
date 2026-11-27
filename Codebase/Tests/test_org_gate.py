"""Org gates: a route admits a caller whose ORG is entitled to a service.

The estate-wide `colab` rung is retired. These tests hold the three properties the
switch must not lose: an org gate asks the IdP about the right service, anything the
edge does not recognise fails CLOSED (to mgmt, never open, never a dropped vhost), and
the identity headers an upstream trusts come only from the auth subrequest.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
TEMPLATES = ROOT / "Codebase" / "Templates"

from Codebase import route_rules  # noqa: E402


class TheGateAROuteGets(unittest.TestCase):
    def gate(self, auth_min):
        return route_rules.auth_gate({"auth_min": auth_min})

    def test_role_rungs_keep_their_own_locations(self):
        self.assertEqual(self.gate("member"), "_auth_member")
        self.assertEqual(self.gate("mgmt"), "_auth_mgmt")

    def test_an_org_level_asks_about_its_service(self):
        self.assertEqual(self.gate("org:tasks"), "_auth_org_tasks")
        self.assertEqual(self.gate("org:file-share"), "_auth_org_file_share")

    def test_no_level_means_no_gate(self):
        self.assertIsNone(self.gate(None))
        self.assertIsNone(self.gate(""))

    def test_the_retired_colab_fails_closed_to_mgmt(self):
        """An unmigrated sites.json may only get NARROWER. Reading colab as member
        would open every old collaborator route to any signed-in stranger."""
        self.assertEqual(self.gate("colab"), "_auth_mgmt")

    def test_anything_unrecognised_fails_closed_to_mgmt(self):
        for bad in ("org:", "org:Tasks", "org:a b", "org:x;y", "org:../mgmt",
                    "org:" + "a" * 40, "admin", "public"):
            self.assertEqual(self.gate(bad), "_auth_mgmt", bad)

    def test_a_bad_service_never_reaches_the_template(self):
        self.assertIsNone(route_rules.org_service({"auth_min": "org:x&min=member"}))


class TheRenderedVhost(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, routes):
        routes = route_rules.annotate_routes(
            [dict({"type": "proxy", "target": "http://192.0.2.1:80"}, **r) for r in routes])
        return self.env.get_template("proxy_https.conf.j2").render(
            domain="example.com", all_domains=["example.com", "www.example.com"],
            routes=routes, cert_path="/fake/cert", internal=False,
            accounts_upstream="192.0.2.18:8087")

    @staticmethod
    def block(out, loc):
        start = out.index("location %s {" % loc)
        return out[start:out.index("\n    }", start)]

    def test_one_subrequest_location_per_service_used(self):
        out = self.render([{"location": "/dag", "auth_min": "org:dag"},
                           {"location": "/dag/tasks", "auth_min": "org:tasks"},
                           {"location": "/dag/x", "auth_min": "org:dag"}])
        flat = " ".join(out.split())
        self.assertEqual(flat.count("location = /_auth_org_dag {"), 1)
        self.assertEqual(flat.count("location = /_auth_org_tasks {"), 1)
        self.assertIn("/account/api/verify?min=member&service=tasks;", flat)
        self.assertNotIn("_auth_colab", out)

    def test_every_auth_subrequest_carries_the_address_the_edge_saw(self):
        """A subrequest inherits the CLIENT's headers, so without this a client-sent
        X-Real-IP (or none, read as the edge's own LAN address) is what the IdP judges a
        LAN-only test account by. Each /_auth_* location sets it from $remote_addr."""
        out = self.render([{"location": "/dag", "auth_min": "org:dag"},
                           {"location": "/m", "auth_min": "mgmt"}])
        for line in out.splitlines():
            if "location = /_auth_" in line:
                self.assertIn("proxy_set_header X-Real-IP $remote_addr;", line, line)
        self.assertGreaterEqual(out.count("location = /_auth_"), 3)

    def test_no_org_route_renders_no_org_location(self):
        out = self.render([{"location": "/blog/admin", "auth_min": "mgmt"}])
        self.assertNotIn("_auth_org_", out)

    def test_the_route_asks_its_own_service(self):
        out = self.render([{"location": "/fileserver", "auth_min": "org:fileserver"}])
        self.assertIn("auth_request /_auth_org_fileserver;", self.block(out, "/fileserver"))

    def test_a_gated_route_forwards_the_orgs_from_the_subrequest(self):
        b = self.block(self.render([{"location": "/drop", "auth_min": "org:drop"}]), "/drop")
        flat = " ".join(b.split())
        self.assertIn("auth_request_set $auth_orgs $upstream_http_x_account_orgs;", flat)
        self.assertIn("proxy_set_header X-Account-Orgs $auth_orgs;", flat)
        self.assertIn("proxy_set_header X-Account-Org-Roles $auth_org_roles;", flat)

    def test_a_gated_route_forwards_whether_the_session_passed_two_steps(self):
        """An upstream that wants two-step (Red Ribbon's /redribbon/social) refuses
        anything but X-Account-MFA: 1, so the edge has to carry Accounts' answer."""
        b = self.block(self.render([{"location": "/redribbon/social", "auth_min": "org:social-review"}]),
                       "/redribbon/social")
        flat = " ".join(b.split())
        self.assertIn("auth_request_set $auth_mfa $upstream_http_x_account_mfa;", flat)
        self.assertIn("proxy_set_header X-Account-MFA $auth_mfa;", flat)

    def test_an_ungated_route_strips_client_supplied_identity(self):
        """Apps now trust X-Account-Orgs to pick whose data to show. On a route
        nothing vouched for, a client could otherwise send its own."""
        b = self.block(self.render([{"location": "/about"}]), "/about")
        flat = " ".join(b.split())
        for h in ("X-Account-Email", "X-Account-Role", "X-Account-Orgs",
                  "X-Account-Org-Roles", "X-Account-MFA"):
            self.assertIn('proxy_set_header %s "";' % h, flat)


if __name__ == "__main__":
    unittest.main()
