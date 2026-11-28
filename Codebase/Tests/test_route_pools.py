"""A route served by several replicas: `targets` becomes one nginx upstream block.

What has to hold, and cannot be seen by reading a sites.json:

  * a pooled route is proxied to the BLOCK, and the block names every member with
    failure accounting OFF (max_fails=0), so a stopped replica costs no request and two
    replicas restarted one after the other never leave "no live upstreams";
  * a request that met a dead member moves on to the next one (proxy_next_upstream),
    without `non_idempotent`: a write that was already sent is never sent twice;
  * a list that cannot be a pool renders the ordinary single-upstream route and never
    a block that fails `nginx -t` (one bad vhost stops the reload for every site);
  * an ordinary route renders exactly as before.

The rules are called directly, the real templates are rendered and read, and where an
nginx binary is on the box the rendered vhost is parsed by `nginx -t` itself.
"""
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "Codebase" / "Templates"

_spec = importlib.util.spec_from_file_location(
    "route_rules", ROOT / "Codebase" / "route_rules.py")
route_rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(route_rules)
_spec = importlib.util.spec_from_file_location(
    "upgrade_map", ROOT / "Codebase" / "upgrade_map.py")
upgrade_map = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(upgrade_map)

A = "http://192.0.2.17:8086"
B = "http://192.0.2.17:8087"


def pooled(**kw):
    return dict({"location": "/app/reports", "type": "proxy", "target": A,
                 "targets": [A, B]}, **kw)


class TheRule(unittest.TestCase):
    def test_two_origins_are_a_pool(self):
        self.assertEqual(route_rules.pool_members(pooled()),
                         ("http", ["192.0.2.17:8086", "192.0.2.17:8087"]))
        self.assertIsNone(route_rules.pool_problem(pooled()))

    def test_a_default_port_is_written_out(self):
        self.assertEqual(
            route_rules.pool_members(pooled(targets=["https://a.internal", "https://b.internal/"])),
            ("https", ["a.internal:443", "b.internal:443"]))
        self.assertEqual(
            route_rules.pool_members(pooled(targets=["http://a.internal", "http://[fd00::2]:81"])),
            ("http", ["a.internal:80", "[fd00::2]:81"]))

    def test_an_ordinary_route_is_not_a_pool_and_has_no_problem(self):
        route = {"location": "/", "type": "proxy", "target": A}
        self.assertIsNone(route_rules.pool_members(route))
        self.assertIsNone(route_rules.pool_problem(route))

    def test_what_cannot_be_a_pool_is_refused_with_a_reason(self):
        for targets in (
            [A],                                  # one upstream is not a pool
            [A, A],                               # the same one twice is still one
            [A, "https://192.0.2.17:8087"],        # mixed schemes
            [A, "http://192.0.2.17:8087/board"],   # a path
            [A, "192.0.2.17:8087"],                # no scheme
            [A, ""],                              # a blank
            [A, None],
            [A, "http://192.0.2.17:8087; } evil {"],
            "http://192.0.2.17:8086,http://192.0.2.17:8087",
        ):
            route = pooled(targets=targets)
            self.assertIsNone(route_rules.pool_members(route), targets)
            self.assertTrue(route_rules.pool_problem(route), targets)

    def test_a_redirect_never_pools(self):
        route = pooled(type="redirect")
        self.assertIsNone(route_rules.pool_members(route))
        self.assertIsNone(route_rules.pool_problem(route))

    def test_names_carry_the_domain_and_the_place(self):
        routes = [{"location": "/a", "target": A}, pooled(), pooled(location="/x")]
        pools = route_rules.stamp_pools("test.example.com", routes)
        self.assertEqual([r["pool"] for r in routes],
                         [None, "edge_pool_test_example_com_2",
                          "edge_pool_test_example_com_3"])
        self.assertEqual([p["name"] for p in pools], [r["pool"] for r in routes[1:]])
        other = [pooled()]
        route_rules.stamp_pools("www.example.com", other)
        self.assertNotIn(other[0]["pool"], [p["name"] for p in pools])
        for p in pools:
            self.assertRegex(p["name"], r"^[A-Za-z0-9_]+$")
            self.assertEqual(p["max_fails"], 0)
            self.assertNotIn("fail_timeout", p)


class TheRenderedVhost(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here; the rule tests above still ran")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, routes, template="proxy_https.conf.j2", domain="www.example.com"):
        route_rules.annotate_routes(routes)
        for r in routes:
            r.setdefault("type", "proxy")
            r.setdefault("target", "http://192.0.2.54:8107")
        pools = route_rules.stamp_pools(domain, routes)
        return self.env.get_template(template).render(
            domain=domain, all_domains=["example.com", "www.example.com"],
            routes=routes, pools=pools, cert_path="/fake/cert", internal=False)

    def _block(self, out, location):
        # in the site's main server, the last one (a port-80 redirect server above it
        # has a `location /` of its own)
        start = out.index("location %s {" % location, out.rindex("\nserver {"))
        return out[start:out.index("\n    }", start)]

    def test_the_pool_and_its_route_in_both_templates(self):
        for template in ("proxy_https.conf.j2", "proxy_http.conf.j2"):
            out = self.render([pooled(), {"location": "/"}], template=template)
            name = "edge_pool_www_example_com_1"
            up = out[out.index("upstream %s {" % name):]
            up = up[:up.index("}")]
            # No failure accounting: a member marked failed sat out its window even
            # after it was back, and two restarts in a row (a rolling deploy) left
            # "no live upstreams": 502 for 11 of 20 requests during a rolling deploy.
            self.assertIn("server 192.0.2.17:8086 max_fails=0;", up)
            self.assertIn("server 192.0.2.17:8087 max_fails=0;", up)
            self.assertNotIn("fail_timeout", up)
            # at http level: before the first server block
            self.assertLess(out.index("upstream " + name), out.index("server {"))
            block = self._block(out, "/app/reports")
            self.assertIn("proxy_pass http://%s;" % name, block)
            self.assertNotIn("proxy_pass http://192.0.2.17", block)
            self.assertIn("proxy_next_upstream error timeout http_502 http_503 http_504;",
                          block)
            self.assertIn("proxy_next_upstream_tries 2;", block)
            self.assertIn("proxy_connect_timeout 3s;", block)
            # A sent write is never repeated on the other replica.
            self.assertNotIn("non_idempotent", out)
            # The route beside it is untouched.
            root = self._block(out, "/")
            self.assertIn("proxy_pass http://192.0.2.54:8107;", root)
            self.assertNotIn("proxy_next_upstream", root)

    def test_a_pooled_route_keeps_its_gate_and_its_socket_headers(self):
        out = self.render([pooled(auth_min="org:tasks"), {"location": "/"}])
        block = self._block(out, "/app/reports")
        self.assertIn("auth_request /_auth_org_tasks;", block)
        self.assertIn("proxy_set_header Upgrade $http_upgrade;", block)
        self.assertIn("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", block)

    def test_no_pool_renders_as_it_always_did(self):
        for template in ("proxy_https.conf.j2", "proxy_http.conf.j2"):
            plain = self.render([{"location": "/app/reports", "target": A},
                                 {"location": "/"}], template=template)
            self.assertNotRegex(plain, r"(?m)^\s*upstream \S+ \{")
            self.assertNotIn("proxy_next_upstream", plain)
            self.assertIn("proxy_pass %s;" % A, self._block(plain, "/app/reports"))
            # and without the `pools` argument at all (an older caller)
            routes = route_rules.annotate_routes([{"location": "/", "type": "proxy",
                                                   "target": A}])
            old = self.env.get_template(template).render(
                domain="x.example.com", all_domains=["x.example.com", "x.example.com"],
                routes=routes, cert_path="/fake/cert", internal=False)
            self.assertIn("proxy_pass %s;" % A, old)

    def test_a_list_that_is_not_a_pool_is_served_by_target_alone(self):
        out = self.render([pooled(targets=[A, "http://192.0.2.17:8087/x"]),
                           {"location": "/"}])
        self.assertNotIn("upstream edge_pool", out)
        self.assertIn("proxy_pass %s;" % A, self._block(out, "/app/reports"))

    def test_nginx_itself_accepts_the_rendered_vhost(self):
        nginx = shutil.which("nginx") or (
            "/usr/sbin/nginx" if Path("/usr/sbin/nginx").exists() else None)
        if not nginx:
            self.skipTest("no nginx binary on this box; the rendered text is read above")
        out = self.render([pooled(auth_min="org:tasks"),
                           pooled(location="/app/reports/internal", internal=True),
                           {"location": "/"}], template="proxy_http.conf.j2")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            # `nginx -t` opens the listening sockets too, and port 80 is root's: a socket
            # file in the temp folder is anyone's.
            self.assertIn("listen 80;", out)
            (d / "site.conf").write_text(
                out.replace("listen 80;", "listen unix:%s/edge.sock;" % d))
            # the drop-in run.sh installs in conf.d: $connection_upgrade, as on a real edge
            (d / upgrade_map.DROPIN_NAME).write_text(upgrade_map.upgrade_map_conf())
            (d / "nginx.conf").write_text(
                "pid %s/nginx.pid;\nerror_log %s/error.log;\nevents {}\n"
                "http {\n  access_log off;\n"
                "  client_body_temp_path %s/b; proxy_temp_path %s/p;\n"
                "  fastcgi_temp_path %s/f; uwsgi_temp_path %s/u; scgi_temp_path %s/s;\n"
                "  include %s/%s;\n"
                "  include %s/site.conf;\n}\n" % ((d,) * 8 + (upgrade_map.DROPIN_NAME, d)))
            r = subprocess.run([nginx, "-t", "-q", "-c", str(d / "nginx.conf"),
                                "-e", str(d / "error.log")],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)


if __name__ == "__main__":
    unittest.main()
