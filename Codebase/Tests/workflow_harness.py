"""A copy of the repo to drive the real scripts end to end, the way a user does: fake
sudo, nginx, systemctl, certbot and openssl first on PATH, and EDGEGATE_NGINX_DIR /
EDGEGATE_ERROR_DIR / EDGEGATE_ACME_DIR pointing into a temporary directory, so nothing
touches the box the suite runs on (test_run_sh.py does the same for run.sh's own rules).

The fake certbot records its arguments and, unless --dry-run, writes a lineage
(<--config-dir>/live/<--cert-name>/{fullchain,privkey}.pem) as the real one would. The
fake openssl says every certificate is far from expiry.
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

FAKE_CERTBOT = r'''
echo "certbot $*" >> "%(log)s"
dry=0; cfg=""; name=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1 ;;
    --config-dir) cfg="$2"; shift ;;
    --cert-name) name="$2"; shift ;;
  esac
  shift
done
[ -f "%(fail)s" ] && exit 1
[ "$dry" = 1 ] && exit 0
mkdir -p "$cfg/live/$name"
echo cert > "$cfg/live/$name/fullchain.pem"
echo key > "$cfg/live/$name/privkey.pem"
'''


def shim(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class RepoCopy(unittest.TestCase):
    """setUp makes the copy; run_sh() runs its run.sh; installed() is what nginx serves."""

    sites = []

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
        for script in ("run.sh", "configure.sh"):
            shutil.copy(ROOT / script, self.repo / script)
        # the host tuning would change this box's sysctls: stubbed in the copy
        shim(self.repo / "Codebase/Setup/host_tuning.sh", "exit 0\n")
        (self.repo / ".venv/bin").mkdir(parents=True)
        (self.repo / ".venv/bin/activate").write_text("")
        if self.sites:
            self.write_sites(self.sites)
        self.nginx = self.tmp / "etc-nginx"
        for d in ("sites-available", "sites-enabled", "conf.d"):
            (self.nginx / d).mkdir(parents=True)
        self.acme = self.tmp / "acme"
        self.log = self.tmp / "calls.log"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        shim(self.bin / "sudo", 'exec "$@"\n')
        shim(self.bin / "python", 'exec %s "$@"\n' % sys.executable)
        shim(self.bin / "nginx", 'echo "nginx $*" >> "%s"\n[ -f "%s" ] && exit 1\nexit 0\n'
             % (self.log, self.tmp / "nginx-fails"))
        shim(self.bin / "systemctl", 'echo "systemctl $*" >> "%s"\n' % self.log)
        shim(self.bin / "certbot", FAKE_CERTBOT % {"log": self.log,
                                                   "fail": self.tmp / "certbot-fails"})
        shim(self.bin / "openssl", "exit 0\n")

    def write_sites(self, sites):
        (self.repo / "Config").mkdir(exist_ok=True)
        (self.repo / "Config/sites.json").write_text(json.dumps(sites))

    def env(self):
        return dict(os.environ, PATH="%s:%s" % (self.bin, os.environ["PATH"]),
                    EDGEGATE_NGINX_DIR=str(self.nginx), EDGEGATE_FORCE_NATIVE="1",
                    EDGEGATE_ERROR_DIR=str(self.tmp / "edge-errors"),
                    EDGEGATE_ACME_DIR=str(self.acme))

    def run_script(self, *argv):
        return subprocess.run(["bash", *map(str, argv)], env=self.env(), cwd=str(self.repo),
                              capture_output=True, text=True, timeout=120)

    def run_sh(self, *args):
        return self.run_script(self.repo / "run.sh", *args)

    def calls(self):
        return self.log.read_text() if self.log.exists() else ""

    def installed(self):
        """{name: text} of every enabled vhost."""
        return {p.name: p.read_text() for p in sorted((self.nginx / "sites-enabled").glob("*.conf"))}
