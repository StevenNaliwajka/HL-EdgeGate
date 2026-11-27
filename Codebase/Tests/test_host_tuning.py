"""host_tuning.sh is run on every deploy, so it has to be idempotent and must only
touch the lines it owns. These tests EXECUTE it against a temp root holding Debian's
stock nginx.conf (stdlib only, so the CI runner's bare python3 can run them)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "Setup" / "host_tuning.sh"

STOCK = """user www-data;
worker_processes auto;
pid /run/nginx.pid;
include /etc/nginx/modules-enabled/*.conf;

events {
\tworker_connections 768;
\t# multi_accept on;
}

http {
\tsendfile on;
}
"""


class HostTuningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "etc/nginx").mkdir(parents=True)
        self.conf = self.root / "etc/nginx/nginx.conf"
        self.conf.write_text(STOCK)

    def tearDown(self):
        self.tmp.cleanup()

    def run_it(self):
        env = dict(os.environ, ROOT=str(self.root), SKIP_APPLY="1")
        subprocess.run(["bash", str(SCRIPT)], env=env, check=True)

    def test_raises_connections_and_fd_limit(self):
        self.run_it()
        text = self.conf.read_text()
        self.assertIn("\tworker_connections 4096;", text)
        self.assertNotIn("768", text)
        lines = text.splitlines()
        self.assertEqual(lines[lines.index("worker_processes auto;") + 1],
                         "worker_rlimit_nofile 8192;")

    def test_second_run_changes_nothing(self):
        self.run_it()
        first = self.conf.read_text()
        self.run_it()
        self.assertEqual(self.conf.read_text(), first)
        self.assertEqual(first.count("worker_rlimit_nofile"), 1)

    def test_leaves_the_rest_of_the_file_alone(self):
        self.run_it()
        text = self.conf.read_text()
        for keep in ("user www-data;", "\t# multi_accept on;", "\tsendfile on;"):
            self.assertIn(keep, text)

    def test_selects_bbr_with_fq(self):
        self.run_it()
        sysctl = (self.root / "etc/sysctl.d/90-edgegate-net.conf").read_text()
        self.assertIn("net.ipv4.tcp_congestion_control = bbr", sysctl)
        self.assertIn("net.core.default_qdisc = fq", sysctl)
        self.assertEqual(
            (self.root / "etc/modules-load.d/edgegate-bbr.conf").read_text().strip(),
            "tcp_bbr")


if __name__ == "__main__":
    unittest.main()
