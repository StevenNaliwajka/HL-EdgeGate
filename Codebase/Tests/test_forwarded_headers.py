"""Every proxied location states the edge's own forwarding headers (the client's address,
the scheme, and the name and port the caller reached) and never passes a client's
X-Forwarded-Host/-Port, X-Forwarded-Prefix or Forwarded on. nginx forwards any request
header it is not told to set, and an app that trusts its proxy builds absolute URLs from
them: a forged `X-Forwarded-Host: attacker.invalid` turned into links (password resets,
manifest start_url) pointing at the attacker. The plain-HTTP template used to send no
X-Forwarded-For/-Proto at all."""
import os
import re
import unittest

try:
    import jinja2
except ImportError:
    jinja2 = None

from Codebase import route_rules

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Templates")
WANT = {
    "X-Forwarded-For": "$proxy_add_x_forwarded_for",
    "X-Forwarded-Host": "$host",
    "X-Forwarded-Port": "$server_port",
    "X-Forwarded-Proto": "$scheme",
    "X-Forwarded-Prefix": '""',
    "Forwarded": '""',
}


def render(name, routes):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), trim_blocks=True, lstrip_blocks=True)
    route_rules.annotate_routes(routes)
    pools = route_rules.stamp_pools("app.example.com", routes)
    return env.get_template(name).render(
        domain="app.example.com", all_domains=["app.example.com", "www.app.example.com"],
        routes=routes, cert_path="/fake/cert", pools=pools)


def proxied_locations(conf):
    """The body of every location that proxy_passes to an upstream (not the internal
    /_auth_* subrequests, which talk to the auth service and set their own)."""
    out = []
    for m in re.finditer(r"\n    location (\S+(?: \S+)?) \{\n(.*?)\n    \}", conf, re.S):
        if m.group(1).startswith("= /_"):
            continue
        if "proxy_pass" in m.group(2):
            out.append((m.group(1), m.group(2)))
    return out


def headers_set(body):
    return {k: v for k, v in re.findall(r"proxy_set_header\s+(\S+)\s+(.+?);", body)}


@unittest.skipIf(jinja2 is None, "jinja2 is not installed")
class ForwardedHeaders(unittest.TestCase):
    def routes(self):
        return [{"location": "/gated/", "type": "proxy", "target": "http://192.0.2.7:8000", "auth_min": "member"},
                {"location": "/", "type": "proxy", "target": "http://192.0.2.7:8000"}]

    def check(self, name, routes=None):
        locs = proxied_locations(render(name, routes or self.routes()))
        self.assertEqual(len(locs), len(routes or self.routes()), locs)
        for loc, body in locs:
            got = headers_set(body)
            for k, v in WANT.items():
                self.assertEqual(got.get(k), v, f"{name} {loc}: {k}")

    def test_https_vhost_sets_its_own(self):
        self.check("proxy_https.conf.j2")

    def test_http_vhost_sets_its_own(self):
        # no auth_min: build_nginx refuses a sign-in gate on a plain-HTTP site
        self.check("proxy_http.conf.j2", [{"location": "/", "type": "proxy",
                                           "target": "http://192.0.2.7:8000"}])

    def test_proxy_routes_of_a_host_site_set_their_own(self):
        routes = [{"location": "/", "type": "host", "target": "/var/www/app"},
                  {"location": "/api/", "type": "proxy", "target": "http://192.0.2.7:8000"}]
        for name in ("host_https.conf.j2", "host_http.conf.j2"):
            locs = proxied_locations(render(name, [dict(r) for r in routes]))
            self.assertEqual([loc for loc, _ in locs], ["/api/"], name)
            for k, v in WANT.items():
                self.assertEqual(headers_set(locs[0][1]).get(k), v, f"{name}: {k}")


if __name__ == "__main__":
    unittest.main()
