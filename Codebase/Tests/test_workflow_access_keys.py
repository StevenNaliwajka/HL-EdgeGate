"""User workflow: sites.json asks for an access rule, ./run.sh deploys. Either the rule
is in the installed vhost, or the site is refused out loud and NOT installed -- never
served open with the rule quietly dropped (an `enable_ssl: false` + `internal: true` site
used to be served to anyone)."""
from Codebase.Tests.workflow_harness import RepoCopy

LAN = {"domain": "lan.example.com", "enable_ssl": False, "internal": True,
       "lan_allow": ["198.18.10.0/24"],
       "routes": [{"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"}]}
GATED_HTTP = {"domain": "gated.example.com", "enable_ssl": False, "internal": False,
              "routes": [{"location": "/", "type": "proxy", "target": "http://192.0.2.11:8080",
                          "auth_min": "member"}]}


class AccessKeys(RepoCopy):
    sites = [LAN, GATED_HTTP]

    def test_internal_over_http_is_enforced(self):
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        conf = self.installed()["lan.example.com.conf"]
        main = conf[conf.rindex("\nserver {"):]
        head = main[:main.index("location")]
        self.assertIn("allow 198.18.10.0/24;", head)
        self.assertIn("deny all;", head)

    def test_a_sign_in_gate_over_http_is_refused_and_not_installed(self):
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[REFUSED] gated.example.com: route /: auth_min on a site without "
                      "enable_ssl", r.stdout)
        self.assertIn("generated NO vhost", r.stdout)
        self.assertNotIn("gated.example.com.conf", self.installed())
        self.assertIn("lan.example.com.conf", self.installed(), "the other site still deploys")

    def test_a_domain_listed_twice_is_refused_not_overwritten(self):
        second = dict(LAN, internal=False, lan_allow=None)
        self.write_sites([LAN, second])
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[REFUSED] lan.example.com: listed twice", r.stdout)
        self.assertIn("allow 198.18.10.0/24;", self.installed()["lan.example.com.conf"])
