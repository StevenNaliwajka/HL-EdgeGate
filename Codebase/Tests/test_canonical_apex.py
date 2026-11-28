"""`"canonical": "apex"`: a site served at its bare name, with www. redirecting to it.

The default (www. canonical, the bare name redirecting) stays as it was for every other site.
Some sites need the reverse: a desktop app or a payment provider's webhook POSTs to the
bare name, and a 301 turns a POST into a GET, so through this edge those requests would
fail.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
TEMPLATES = ROOT / "Codebase" / "Templates"

from Codebase import route_rules  # noqa: E402
from Codebase.build_nginx import canonical_name  # noqa: E402


class CanonicalName(unittest.TestCase):
    def test_www_by_default_and_apex_when_asked(self):
        both = ["example.org", "www.example.org"]
        self.assertEqual(canonical_name({}, both), "www.example.org")
        self.assertEqual(canonical_name({"canonical": "apex"}, both), "example.org")
        self.assertEqual(canonical_name({"canonical": "APEX "}, both), "example.org")
        self.assertEqual(canonical_name({"canonical": "www"}, both), "www.example.org")
        sub = ["git.example.net", "git.example.net"]
        self.assertEqual(canonical_name({"canonical": "apex"}, sub), "git.example.net")


class TheRenderedVhost(unittest.TestCase):
    def setUp(self):
        try:
            from jinja2 import Environment, FileSystemLoader
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)))

    def render(self, canonical):
        routes = route_rules.annotate_routes([{"location": "/", "type": "proxy", "target": "http://203.0.113.60:8081"}])
        kw = dict(domain="example.org", all_domains=["example.org", "www.example.org"],
                  routes=routes, cert_path="/fake/cert", internal=False, accounts_upstream="198.51.100.18:8087")
        if canonical is not None:
            kw["canonical"] = canonical
        return " ".join(self.env.get_template("proxy_https.conf.j2").render(**kw).split())

    def test_apex_canonical_serves_the_bare_name_and_redirects_www(self):
        out = self.render("example.org")
        self.assertIn("server_name www.example.org; ssl_certificate /fake/cert/live/example.org/fullchain.pem; "
                      "ssl_certificate_key /fake/cert/live/example.org/privkey.pem; return 301 https://example.org$request_uri;", out)
        self.assertIn("# Main HTTPS proxy server { listen 443 ssl; server_name example.org;", out)
        # port 80: every name goes to the canonical one (the HTTP-01 challenge aside)
        self.assertIn("location / { return 301 https://example.org$request_uri; }", out)
        self.assertNotIn("return 301 https://www.example.org", out)

    def test_without_it_the_vhost_is_what_it_always_was(self):
        for canonical in (None, "www.example.org"):
            out = self.render(canonical)
            self.assertIn("server_name example.org; ssl_certificate /fake/cert/live/example.org/fullchain.pem; "
                          "ssl_certificate_key /fake/cert/live/example.org/privkey.pem; return 301 https://www.example.org$request_uri;", out)
            self.assertIn("# Main HTTPS proxy server { listen 443 ssl; server_name www.example.org;", out)


if __name__ == "__main__":
    unittest.main()
