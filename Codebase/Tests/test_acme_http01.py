"""HTTP-01 with nginx running: certbot --webroot writes the token, and every port-80
server answers /.well-known/acme-challenge/ from that webroot before it redirects.

It used to be certbot --standalone, which binds port 80 itself and so fails whenever
nginx is up -- i.e. always, on an edge. A brand-new site also had no port-80 server at
all until it had a certificate, so the CA could not have reached it either way: such a
site now gets a bootstrap conf (challenge + redirect) and the certificate on the next
pass (build_nginx.acme_ready, run.sh / edgegate-apply)."""
import os
import re
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:
    jinja2 = None

# stdlib-only: ci-test.sh runs this from Codebase/Tests without pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from Codebase import route_rules  # noqa: E402

CODEBASE = Path(__file__).resolve().parents[1]
TEMPLATES = CODEBASE / "Templates"
HOOK = CODEBASE / "Setup" / "certbot_deploy_hook.sh"
ACME = "location ^~ /.well-known/acme-challenge/ {"


def render(name, **kw):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TEMPLATES)))
    routes = route_rules.annotate_routes([
        {"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"}])
    kw.setdefault("internal", True)
    return env.get_template(name).render(
        domain="example.com", all_domains=["example.com", "www.example.com"], routes=routes,
        cert_path="/fake/cert", **kw)


def port80_servers(conf):
    return [b for b in re.findall(r"(?ms)^server \{\n(.*?)^\}", conf) if "listen 80;" in b]


@unittest.skipIf(jinja2 is None, "jinja2 is not installed")
class ChallengeLocation(unittest.TestCase):
    def test_every_port_80_server_answers_the_challenge(self):
        for name in sorted(n for n in os.listdir(TEMPLATES) if n.endswith(".conf.j2")):
            servers = port80_servers(render(name))
            self.assertTrue(servers, name)
            for body in servers:
                self.assertIn(ACME, body, name)
                acme = body[body.index(ACME):]
                acme = acme[:acme.index("\n    }")]
                self.assertIn("allow all;", acme, name)
                self.assertIn("root /var/www/edge-acme;", acme, name)
                # no server-level `return`: it would answer before the location matched
                self.assertNotRegex(body, r"(?m)^    return ", name)

    def test_the_webroot_is_the_one_build_nginx_passes(self):
        self.assertIn("root /srv/acme;", render("proxy_https.conf.j2", acme_root="/srv/acme"))

    def test_the_bootstrap_is_port_80_only(self):
        out = render("acme_bootstrap.conf.j2", canonical="www.example.com")
        self.assertNotIn("listen 443", out)
        self.assertIn("server_name example.com www.example.com;", out)
        self.assertIn("return 301 https://www.example.com$request_uri;", out)


class AcmeReady(unittest.TestCase):
    def setUp(self):
        try:
            from Codebase import build_nginx
        except ImportError:
            self.skipTest("jinja2 is not installed")
        self.build_nginx = build_nginx
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.nginx = Path(self.tmp.name)
        (self.nginx / "sites-enabled").mkdir()

    def test_only_an_installed_conf_with_the_location_counts(self):
        ready = self.build_nginx.acme_ready
        self.assertFalse(ready("new.example.com", self.nginx))
        conf = self.nginx / "sites-enabled" / "new.example.com.conf"
        conf.write_text("server { listen 80; return 301 https://new.example.com; }\n")
        self.assertFalse(ready("new.example.com", self.nginx), "an older EdgeGate's conf")
        conf.write_text("server {\n    " + ACME + "\n    }\n}\n")
        self.assertTrue(ready("new.example.com", self.nginx))


class DeployHook(unittest.TestCase):
    """certbot_deploy_hook.sh reloads a RUNNING nginx whose config passes nginx -t."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.tmp)]))
        (self.tmp / "bin").mkdir()
        self.log = self.tmp / "nginx.log"
        nginx = self.tmp / "bin" / "nginx"
        nginx.write_text('#!/bin/sh\necho "nginx $*" >> "%s"\n[ "$1" = -t ] && [ -f "%s" ] && exit 1\nexit 0\n'
                         % (self.log, self.tmp / "bad"))
        nginx.chmod(0o755)
        self.pid = self.tmp / "nginx.pid"

    def run_hook(self):
        env = dict(os.environ, PATH="%s:%s" % (self.tmp / "bin", os.environ["PATH"]),
                   EDGEGATE_NGINX_PID=str(self.pid))
        r = subprocess.run(["sh", str(HOOK)], env=env, capture_output=True, text=True, timeout=20)
        return r, (self.log.read_text() if self.log.exists() else "")

    def test_it_is_executable(self):
        self.assertTrue(os.access(HOOK, os.X_OK))

    def test_a_running_nginx_is_reloaded(self):
        self.pid.write_text(str(os.getpid()))
        r, calls = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, "nginx -t -q\nnginx -s reload\n")

    def test_no_nginx_running_is_not_an_error(self):
        r, calls = self.run_hook()
        self.assertEqual((r.returncode, calls), (0, ""))
        self.pid.write_text("999999999")
        r, calls = self.run_hook()
        self.assertEqual((r.returncode, calls), (0, ""))

    def test_a_config_that_fails_nginx_t_is_not_reloaded(self):
        self.pid.write_text(str(os.getpid()))
        (self.tmp / "bad").touch()
        r, calls = self.run_hook()
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("reload", calls)


if __name__ == "__main__":
    unittest.main()
