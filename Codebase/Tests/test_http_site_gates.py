"""A plain-HTTP site (`enable_ssl: false`) honours the same access keys as an HTTPS one.

It used to ignore all of them: an `enable_ssl: false` + `internal: true` site was served
to anyone, `internal`/`vpn_only` routes were open, and `canonical` was ignored. A key that
restricts access must never be silently dropped, so the HTTP template now renders
`internal`, `vpn_only`, `vpn_users` and `canonical`, and build_nginx refuses `auth_min`
there (test_site_problems.py)."""
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:
    jinja2 = None

from Codebase import route_rules

TEMPLATES = Path(__file__).resolve().parents[1] / "Templates"


def render(routes, name="proxy_http.conf.j2", **kw):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TEMPLATES)))
    routes = route_rules.annotate_routes([dict(r, type=r.get("type", "proxy"),
                                               target=r.get("target", "http://192.0.2.10:8080"))
                                          for r in routes])
    kw.setdefault("all_domains", ["app.example.com", "app.example.com"])
    return env.get_template(name).render(domain=kw["all_domains"][0], routes=routes, **kw)


def main_server(out):
    return out[out.rindex("\nserver {"):]


def block(out, loc):
    start = out.index("location %s {" % loc, out.rindex("\nserver {"))
    return out[start:out.index("\n    }", start)]


@unittest.skipIf(jinja2 is None, "jinja2 is not installed")
class HttpSiteGates(unittest.TestCase):
    def test_an_internal_http_site_admits_only_the_lan_and_vpn(self):
        out = render([{"location": "/"}], internal=True, lan_allow=["198.18.10.0/24"],
                     vpn_allow=["10.8.0.0/24"])
        server = main_server(out)
        head = server[:server.index("location")]
        self.assertIn("allow 198.18.10.0/24;", head)
        self.assertIn("allow 10.8.0.0/24;", head)
        self.assertIn("deny all;", head)

    def test_an_absent_internal_flag_means_closed_as_on_https(self):
        server = main_server(render([{"location": "/"}]))
        self.assertIn("deny all;", server[:server.index("location")])

    def test_a_public_http_site_has_no_server_allowlist(self):
        server = main_server(render([{"location": "/"}], internal=False))
        self.assertNotIn("deny all;", server[:server.index("location")])

    def test_internal_and_vpn_only_routes_are_gated(self):
        out = render([{"location": "/"}, {"location": "/admin", "internal": True},
                      {"location": "/ops", "vpn_only": True}],
                     internal=False, vpn_allow=["10.8.0.0/24"], vpn_user_range="10.8.0.128/25")
        self.assertIn("deny all;", block(out, "/admin"))
        ops = block(out, "/ops")
        self.assertIn("allow 10.8.0.0/24;", ops)
        self.assertNotIn("allow 192.168.0.0/16;", ops)
        self.assertLess(ops.index("deny 10.8.0.128/25;"), ops.index("allow 10.8.0.0/24;"))
        self.assertNotIn("deny all;", block(out, "/"))

    def test_the_acme_challenge_stays_reachable_on_an_internal_site(self):
        out = render([{"location": "/"}], internal=True)
        acme = block(out, "^~ /.well-known/acme-challenge/")
        self.assertIn("allow all;", acme)

    def test_canonical_apex_on_http(self):
        out = render([{"location": "/"}], internal=False,
                     all_domains=["example.com", "www.example.com"], canonical="example.com")
        self.assertIn("server_name www.example.com;", out)
        self.assertIn("return 301 http://example.com$request_uri;", out)
        self.assertIn("server_name example.com;", main_server(out))
        self.assertNotIn("http://www.example.com$request_uri", out)

    def test_www_is_canonical_by_default_on_http(self):
        out = render([{"location": "/"}], internal=False,
                     all_domains=["example.com", "www.example.com"])
        self.assertIn("return 301 http://www.example.com$request_uri;", out)
        self.assertIn("server_name www.example.com;", main_server(out))


if __name__ == "__main__":
    unittest.main()
