"""README.md documents every knob the code reads: each EDGEGATE_* environment variable,
each command-line flag of run.sh and edgegate-apply, each route type and route key the
templates act on, and what the sign-in redirect needs (the site's own /accounts page).
Several of them (redirect, stream, the env vars, --no-reload) used to be undocumented."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from Codebase import route_rules  # noqa: E402

README = (ROOT / "README.md").read_text()
# Set by the scripts for their own second pass, never by a user.
INTERNAL = {"EDGEGATE_ACME_PASS"}


def code_files():
    for p in [ROOT / "run.sh", ROOT / "Dockerfile", *ROOT.joinpath("docker").iterdir(),
              *ROOT.joinpath("Codebase").rglob("*")]:
        if p.is_file() and "Tests" not in p.parts and "__pycache__" not in p.parts:
            yield p


class ReadmeDocuments(unittest.TestCase):
    def test_every_environment_variable(self):
        names = set()
        for p in code_files():
            names |= set(re.findall(r"\bEDGEGATE_[A-Z_]+\b", p.read_text(errors="replace")))
        self.assertIn("EDGEGATE_RELOAD_CMD", names)
        for name in sorted(names - INTERNAL):
            self.assertIn("`%s`" % name, README, name)

    def test_every_flag(self):
        for script in (ROOT / "run.sh", ROOT / "docker" / "edgegate-apply"):
            flags = re.findall(r"^\s*(--[a-z-]+)\)", script.read_text(), re.M)
            self.assertTrue(flags, script.name)
            for flag in flags:
                self.assertIn("`%s`" % flag, README, "%s %s" % (script.name, flag))

    def test_every_route_type_and_route_key(self):
        for kind in route_rules.ROUTE_TYPES:
            self.assertIn("`%s`" % kind, README, kind)
        keys = set(re.findall(r"\broute\.([a-z_0-9]+)", (ROOT / "Codebase/Templates/_route.j2").read_text()))
        # stamped by route_rules.annotate_routes / stamp_pools, not written by a user
        keys -= {"error_page_403", "satisfy", "auth_gate", "org_gate", "pool", "pool_scheme",
                 "pool_connect_timeout", "type", "target", "location"}
        self.assertIn("stream", keys)
        for key in sorted(keys | set(route_rules.GATE_KEYS)):
            self.assertIn("`%s`" % key, README, key)

    def test_the_sign_in_redirect_needs_the_sites_own_accounts_page(self):
        self.assertIn("must serve that `/accounts` page itself", README)

    def test_native_renewal_and_the_deploy_hook(self):
        self.assertIn("Renewal is `./run.sh`", README)
        self.assertIn("certbot_deploy_hook.sh", README)

    def test_the_image_and_the_docs_agree_on_dns_plugins(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("python3-certbot-dns-cloudflare", dockerfile)
        self.assertNotIn("porkbun", dockerfile.split("RUN", 1)[1].split("\n\n")[0].lower())
        self.assertIn("It has no Porkbun plugin", README)


if __name__ == "__main__":
    unittest.main()
