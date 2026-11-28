"""No vhost tells a caller which nginx it runs. Every server block the templates render
sets `server_tokens off`, so the Server header (and nginx's own error pages) say `nginx`
with no version (a stock nginx sends `Server: nginx/1.22.1`, which tells a scanner which
CVEs to try). Per server block, not once at http level: each vhost is its own file inside
http {}, and a second http-level server_tokens is a duplicate directive."""
import os
import re
import unittest

try:
    import jinja2
except ImportError:  # the stdlib-only run (ci-test.sh) skips the render tests
    jinja2 = None

from Codebase import route_rules

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Templates")


def render(name):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), trim_blocks=True, lstrip_blocks=True)
    routes = [{"location": "/gated/", "type": "proxy", "target": "http://192.0.2.7:8000", "auth_min": "member"},
              {"location": "/files", "type": "host", "target": "/var/www/files"},
              {"location": "/", "type": "proxy", "target": "http://192.0.2.7:8000"}]
    route_rules.annotate_routes(routes)
    pools = route_rules.stamp_pools("app.example.com", routes)
    return env.get_template(name).render(
        domain="app.example.com", all_domains=["app.example.com", "www.app.example.com"],
        routes=routes, cert_path="/fake/cert", pools=pools)


def server_blocks(conf):
    """The top-level server { ... } blocks of a rendered vhost file."""
    return re.findall(r"(?ms)^server \{\n(.*?)^\}", conf)


@unittest.skipIf(jinja2 is None, "jinja2 is not installed")
class ServerTokens(unittest.TestCase):
    def vhost_templates(self):
        names = sorted(n for n in os.listdir(TEMPLATES) if n.endswith(".conf.j2"))
        self.assertIn("acme_bootstrap.conf.j2", names)
        return names

    def test_every_server_block_hides_the_version(self):
        for name in self.vhost_templates():
            conf = render(name)
            blocks = server_blocks(conf)
            self.assertTrue(blocks, name)
            for body in blocks:
                self.assertRegex(body, r"(?m)^    server_tokens off;", name)

    def test_never_at_http_level(self):
        for name in self.vhost_templates():
            self.assertNotRegex(render(name), r"(?m)^server_tokens", name)


if __name__ == "__main__":
    unittest.main()
