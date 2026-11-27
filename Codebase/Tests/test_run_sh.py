"""run.sh, end to end: the real script on a copy of the repo, with fake sudo, nginx and
systemctl first on PATH and EDGEGATE_NGINX_DIR pointing at a temporary /etc/nginx, so
it never touches the box it runs on.

The three things a user relies on: a dry run installs and deletes nothing; a run installs
the rendered vhosts, removes stale ones and reloads; and a render that fails `nginx -t`
is taken back out, leaving exactly what was installed before.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SITES = [{"domain": "app.example.com", "enable_ssl": False,
          "routes": [{"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"}]}]


def _shim(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class RunSh(unittest.TestCase):
    def setUp(self):
        try:
            import jinja2  # noqa: F401
        except ImportError:
            self.skipTest("jinja2 is not installed here")
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        shutil.copytree(ROOT / "Codebase", self.repo / "Codebase",
                        ignore=shutil.ignore_patterns("Tests", "__pycache__"))
        shutil.copy(ROOT / "run.sh", self.repo / "run.sh")
        # the host tuning would change this box's sysctls: stubbed in the copy
        _shim(self.repo / "Codebase/Setup/host_tuning.sh", "exit 0\n")
        (self.repo / "Config").mkdir()
        (self.repo / "Config/sites.json").write_text(json.dumps(SITES))
        (self.repo / ".venv/bin").mkdir(parents=True)
        (self.repo / ".venv/bin/activate").write_text("")
        self.nginx = self.tmp / "etc-nginx"
        for d in ("sites-available", "sites-enabled", "conf.d"):
            (self.nginx / d).mkdir(parents=True)
        self.log = self.tmp / "calls.log"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        _shim(self.bin / "sudo", 'exec "$@"\n')
        _shim(self.bin / "python", 'exec %s "$@"\n' % sys.executable)
        _shim(self.bin / "nginx", 'echo "nginx $*" >> "%s"\n[ -f "%s" ] && exit 1\nexit 0\n'
              % (self.log, self.tmp / "nginx-fails"))
        _shim(self.bin / "systemctl", 'echo "systemctl $*" >> "%s"\n' % self.log)

    def run_sh(self, *args):
        env = dict(os.environ, PATH="%s:%s" % (self.bin, os.environ["PATH"]),
                   EDGEGATE_NGINX_DIR=str(self.nginx), EDGEGATE_FORCE_NATIVE="1",
                   EDGEGATE_ERROR_DIR=str(self.tmp / "edge-errors"))
        return subprocess.run(["bash", str(self.repo / "run.sh"), *args], env=env,
                              capture_output=True, text=True, timeout=60)

    def calls(self):
        return self.log.read_text() if self.log.exists() else ""

    def install(self, name, text):
        (self.nginx / "sites-available" / name).write_text(text)
        (self.nginx / "sites-enabled" / name).symlink_to(self.nginx / "sites-available" / name)

    def installed(self):
        out = {}
        for d in ("sites-available", "sites-enabled"):
            for p in sorted((self.nginx / d).glob("*.conf")):
                out["%s/%s" % (d, p.name)] = (p.is_symlink(), p.read_text())
        return out

    def test_a_dry_run_installs_and_deletes_nothing(self):
        self.install("old.example.com.conf", "server { listen 80; }\n")
        before = self.installed()
        r = self.run_sh("--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.installed(), before)
        self.assertTrue((self.repo / "GeneratedConfs/app.example.com.conf").exists())
        self.assertNotIn("reload", self.calls())
        self.assertFalse((self.nginx / "conf.d/10-edge-requests.conf").exists())

    def test_a_run_installs_the_sites_removes_stale_ones_and_reloads(self):
        self.install("old.example.com.conf", "server { listen 80; }\n")
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = self.installed()
        self.assertEqual(sorted(got), ["sites-available/app.example.com.conf",
                                       "sites-enabled/app.example.com.conf"])
        self.assertTrue(got["sites-enabled/app.example.com.conf"][0], "enabled is a symlink")
        self.assertIn("server_name app.example.com", got["sites-available/app.example.com.conf"][1])
        self.assertIn("nginx -t", self.calls())
        self.assertIn("systemctl reload nginx", self.calls())
        self.assertIn("Deployment completed successfully", r.stdout)

    def test_a_config_that_fails_nginx_t_is_taken_back_out(self):
        self.install("old.example.com.conf", "server { listen 80; }\n")
        self.install("app.example.com.conf", "# the last good render\n")
        before = self.installed()
        (self.tmp / "nginx-fails").touch()
        r = self.run_sh()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.installed(), before)
        self.assertNotIn("reload", self.calls())
        self.assertIn("Restored the configs", r.stdout)

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(self.run_sh().returncode, 0)
        first = self.installed()
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.installed(), first)

    def test_an_unknown_flag_is_refused_before_anything_runs(self):
        r = self.run_sh("--bogus")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Unknown argument", r.stdout)
        self.assertEqual(self.calls(), "")


if __name__ == "__main__":
    unittest.main()
