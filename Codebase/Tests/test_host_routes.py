"""`host` routes (serve a directory) render in every template.

They used to work nowhere: a host route inside a proxy site rendered
`proxy_pass /var/www/files;`, and a site whose ROOT route was host rendered `root None;`
(the host templates read a site-level `target` that build_nginx always passed as None), so
the example a fresh ./configure.sh wrote produced vhosts nginx refuses or serves wrongly.
"""
import json
import re
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:
    jinja2 = None

from Codebase import route_rules

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "Codebase" / "Templates"
ALL = ("proxy_https.conf.j2", "proxy_http.conf.j2", "host_https.conf.j2", "host_http.conf.j2")


def render(name, routes, **kw):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TEMPLATES)))
    routes = route_rules.annotate_routes([dict(r) for r in routes])
    kw.setdefault("internal", False)
    return env.get_template(name).render(
        domain="example.com", all_domains=["example.com", "www.example.com"], routes=routes,
        pools=route_rules.stamp_pools("example.com", routes), cert_path="/fake/cert", **kw)


def block(out, loc):
    start = out.index("location %s {" % loc, out.rindex("\nserver {"))
    return out[start:out.index("\n    }", start)]


@unittest.skipIf(jinja2 is None, "jinja2 is not installed")
class HostRoutes(unittest.TestCase):
    def test_a_host_sub_route_serves_its_directory_in_every_template(self):
        routes = [{"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"},
                  {"location": "/files", "type": "host", "target": "/var/www/files"}]
        for name in ALL:
            out = render(name, routes)
            self.assertNotIn("proxy_pass /var/www", out, name)
            b = block(out, "/files/")
            self.assertIn("alias /var/www/files/;", b, name)
            self.assertNotIn("proxy_pass", b, name)
            # /files itself is sent to /files/: an alias under a path without the slash
            # would also serve /files-other/... from a sibling directory
            self.assertIn("location = /files {\n        return 301 /files/;", out, name)

    def test_a_host_root_route_serves_its_directory_in_every_template(self):
        for name in ALL:
            out = render(name, [{"location": "/", "type": "host", "target": "/var/www/site"}])
            self.assertNotIn("None", out, name)
            self.assertNotRegex(out, r"(?m)^\s*root (?!/var/www/edge-)", name)
            self.assertIn("alias /var/www/site/;", block(out, "/"), name)

    def test_a_target_with_a_trailing_slash_is_not_doubled(self):
        out = render("proxy_https.conf.j2", [{"location": "/docs/", "type": "host",
                                              "target": "/srv/docs/"}])
        self.assertIn("alias /srv/docs/;", out)
        self.assertNotIn("location = /docs/", out)

    def test_a_host_route_keeps_its_gates(self):
        out = render("host_https.conf.j2", [
            {"location": "/", "type": "host", "target": "/var/www/site", "internal": True},
            {"location": "/staff/", "type": "host", "target": "/var/www/staff", "auth_min": "member"}])
        self.assertIn("deny all;", block(out, "/"))
        self.assertIn("auth_request /_auth_member;", block(out, "/staff/"))
        self.assertIn("location = /_auth_member", out)

    def test_an_internal_host_site_is_internal(self):
        for name in ("host_https.conf.j2", "host_http.conf.j2"):
            out = render(name, [{"location": "/", "type": "host", "target": "/var/www/site"}],
                         internal=True)
            main = out[out.rindex("\nserver {"):]
            self.assertIn("deny all;", main[:main.index("location")], name)

    def test_a_redirect_route_renders_in_every_template(self):
        for name in ALL:
            out = render(name, [{"location": "/", "type": "host", "target": "/var/www/site"},
                                {"location": "/old", "type": "redirect",
                                 "target": "https://new.example.org"}])
            self.assertIn("location /old {\n        return 301 https://new.example.org$request_uri;",
                          out, name)

    def test_the_example_config_renders_without_a_hole(self):
        """Every site of the example create_config.sh writes, through the template
        build_nginx would pick: no None, no proxy_pass to something that is not a URL."""
        from Codebase.build_nginx import template_for
        text = (ROOT / "Codebase/Setup/create_config.sh").read_text()
        sites = json.loads(text.split("<< 'EOF'\n", 1)[1].split("\nEOF", 1)[0])
        for site in sites:
            name, _ = template_for(site["routes"], site.get("enable_ssl", False))
            out = render(name, site["routes"], internal=site.get("internal", True))
            self.assertNotIn("None", out, site["domain"])
            for target in re.findall(r"proxy_pass (\S+);", out):
                self.assertRegex(target, r"^https?://", site["domain"])


if __name__ == "__main__":
    unittest.main()
