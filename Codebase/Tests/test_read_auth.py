"""route_rules.read_auth + the template: a read-only git credential for one path, from
listed addresses, on fetches that bring none."""
import os
import re
import unittest

import jinja2

from Codebase import route_rules

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Templates")
BASIC = "Basic Z2l0bGFiK2RlcGxveS10b2tlbi0xOmdsZHQtYWJj"
RA = {"allow": ["192.0.2.69", "10.8.0.65/32"], "basic": BASIC}


class Rule(unittest.TestCase):
    def test_a_good_one_is_kept_and_normalised(self):
        self.assertEqual(route_rules.read_auth({"read_auth": RA}),
                         {"allow": ["192.0.2.69/32", "10.8.0.65/32"], "basic": BASIC})

    def test_anything_malformed_drops_it_all(self):
        for bad in ({"allow": ["192.0.2.1"], "basic": BASIC + '"; deny all;'},
                    {"allow": ["192.0.2.1"], "basic": "Bearer x"},
                    {"allow": ["not an ip"], "basic": BASIC},
                    {"allow": [], "basic": BASIC},
                    "Basic xyz", None):
            self.assertIsNone(route_rules.read_auth({"read_auth": bad}), bad)
        self.assertIsNone(route_rules.read_auth({}))


class Template(unittest.TestCase):
    def render(self, routes):
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), trim_blocks=True, lstrip_blocks=True)
        route_rules.annotate_routes(routes)
        return env.get_template("proxy_https.conf.j2").render(
            domain="git.example.com", all_domains=["git.example.com", "git.example.com"],
            routes=routes, cert_path="/fake/cert")

    def routes(self):
        return [{"location": "/root/admin.git/", "type": "proxy", "target": "http://198.51.100.7", "read_auth": dict(RA)},
                {"location": "/", "type": "proxy", "target": "http://198.51.100.7"}]

    def test_the_route_sends_the_mapped_header_and_no_other_route_does(self):
        out = self.render(self.routes())
        self.assertIn("geo $remote_addr $edge_ra_git_example_com_1_src {", out)
        self.assertIn("192.0.2.69/32 1;", out)
        m = re.search(r'map "\$edge_ra_git_example_com_1_src:\$http_authorization:\$arg_service:\$uri" '
                      r'\$edge_ra_git_example_com_1 \{\s*default \$http_authorization;\s*'
                      r'"(~\^1::\(git-upload-pack\)\?:\.\*/\(info/refs\|git-upload-pack\)\$)" "' + re.escape(BASIC) + '";', out)
        self.assertTrue(m, out[:1500])
        admin = out[out.index("location /root/admin.git/ {"):]
        admin = admin[:admin.index("\n    }")]
        self.assertIn("proxy_set_header Authorization $edge_ra_git_example_com_1;", admin)
        root = out[out.index("location / {"):]
        self.assertNotIn("proxy_set_header Authorization", root[:root.index("\n    }")])

    def test_the_map_lets_through_only_bare_fetches_from_allowed_addresses(self):
        rx = re.compile(r"^1::(git-upload-pack)?:.*/(info/refs|git-upload-pack)$")
        ok = ["1::git-upload-pack:/root/admin.git/info/refs", "1:::/root/admin.git/git-upload-pack"]
        no = ["1::git-receive-pack:/root/admin.git/info/refs",   # a push
              "1:::/root/admin.git/git-receive-pack",
              "0::git-upload-pack:/root/admin.git/info/refs",    # another address
              "1:Basic eHl6:git-upload-pack:/root/admin.git/info/refs",  # brought its own
              "1:::/root/admin.git/info/lfs/objects"]
        self.assertTrue(all(rx.match(k) for k in ok))
        self.assertFalse(any(rx.match(k) for k in no))

    def test_no_read_auth_renders_nothing_new(self):
        out = self.render([{"location": "/", "type": "proxy", "target": "http://198.51.100.7"}])
        self.assertNotIn("edge_ra_", out)


if __name__ == "__main__":
    unittest.main()
