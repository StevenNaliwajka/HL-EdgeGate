"""docker/health.py (the container HEALTHCHECK and the deploy's --serve probe): it must find
every TLS name the installed vhosts serve -- and only real names -- because --serve fails
the deploy unless each one answers with a valid certificate. Stdlib only."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("edge_health", HERE.parent.parent / "docker" / "health.py")
health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(health)

CONF = """# Managed by NginxDeployer
server {
    listen 80;
    server_name example.com www.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name example.com www.example.com;
    ssl_certificate /root/HL-EdgeGate/Certs/example.com/live/example.com/fullchain.pem;
}
"""
OTHER = """server {
    listen 443 ssl;
    server_name git.example.com;
}
server {
    listen 443 ssl default_server;
    server_name _;
}
server {
    listen 80;
    server_name only-http.example;
}
"""


class Names(unittest.TestCase):
    def test_only_tls_names_and_no_catch_alls(self):
        with tempfile.TemporaryDirectory() as d:
            for n, txt in (("example.com.conf", CONF), ("git.conf", OTHER), ("x.disabled", OTHER)):
                Path(d, n).write_text(txt)
            real_glob = health.glob.glob
            with mock.patch.object(health.glob, "glob",
                                   lambda p: real_glob(os.path.join(d, "*.conf"))):
                got = health.names()
        self.assertEqual(got, ["example.com", "git.example.com", "www.example.com"])

    def test_no_master_is_unhealthy(self):
        with mock.patch.object(health, "master_alive", return_value=False):
            self.assertEqual(health.main([]), 1)


if __name__ == "__main__":
    unittest.main()
