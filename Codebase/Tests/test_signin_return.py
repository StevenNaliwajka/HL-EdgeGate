"""A gated page that bounces you to sign in gets you back afterwards.

@signin carries the original request URI as ?from=, LAST, because the account page (/accounts since 2026-10-15; /account 301s there) reads
it raw to the end of the query (nginx can't URL-encode, and the URI may carry its own
`?a=1&b=2`). The account page only follows a same-site path, so this can't redirect
anywhere the vhost doesn't serve.
"""
import pathlib
import unittest

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "Templates"

try:
    import jinja2
except ImportError:          # the CI runner has no jinja2; render tests skip there
    jinja2 = None


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class SigninReturn(unittest.TestCase):
    def test_signin_redirect_carries_the_request_uri_last(self):
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TEMPLATES)))
        out = env.get_template("proxy_https.conf.j2").render(
            all_domains=["example.com", "www.example.com"], routes=[], cert_path="/c")
        lines = [ln.strip() for ln in out.splitlines() if "location @signin" in ln]
        self.assertEqual(lines, ["location @signin { return 302 "
                                 "https://www.example.com/accounts?from=$request_uri; }"])


if __name__ == "__main__":
    unittest.main()
