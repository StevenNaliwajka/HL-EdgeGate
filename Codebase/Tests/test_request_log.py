"""The structured request log (Codebase/request_log.py): what it records, what it must
never record, and that installing it cannot end the combined log.

Stdlib only (unittest), so the CI runner's bare python3 runs it. There is no nginx on
the runner, so the directive is checked by PARSING it: the format is one quoted nginx
string whose every variable is substituted and the result loaded as JSON. The built
image is where a real `nginx -t` and a real request prove it (ci-image-test.sh).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CODEBASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODEBASE.parent))

from Codebase import request_log  # noqa: E402

DEBIAN_NGINX_CONF = """user www-data;
http {
\tsendfile on;
\taccess_log /var/log/nginx/access.log;
\terror_log /var/log/nginx/error.log;
\tinclude /etc/nginx/conf.d/*.conf;
\tinclude /etc/nginx/sites-enabled/*;
}
"""

REQUIRED = {"$time_iso8601", "$host", "$server_name", "$request_method", "$uri", "$status",
            "$body_bytes_sent", "$request_time", "$upstream_response_time",
            "$upstream_status", "$upstream_addr", "$ssl_protocol", "$remote_addr",
            "$request_id"}


def directives(text):
    """[[word, ...]] for each `;`-terminated directive: comments dropped, single-quoted
    strings kept whole. Raises on an unterminated string or directive."""
    out, cur, tok, i, n = [], [], "", 0, len(text)
    while i < n:
        c = text[i]
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "'":
            j = text.index("'", i + 1)
            cur.append(text[i + 1:j])
            i = j + 1
            continue
        if c in " \t\n;":
            if tok:
                cur.append(tok)
                tok = ""
            if c == ";":
                out.append(cur)
                cur = []
            i += 1
            continue
        tok += c
        i += 1
    if tok or cur:
        raise ValueError("unterminated directive: %r" % (cur + [tok]))
    return out


class LogFormatTest(unittest.TestCase):
    def setUp(self):
        self.conf = request_log.request_log_conf(DEBIAN_NGINX_CONF)
        self.dirs = directives(self.conf)
        self.fmt = next(d for d in self.dirs if d[0] == "log_format")

    def test_it_is_one_json_escaped_format(self):
        self.assertEqual(["log_format", "edge_requests", "escape=json"], self.fmt[:3])
        self.assertEqual(4, len(self.fmt))
        self.assertEqual(1, sum(1 for d in self.dirs if d[0] == "log_format"))

    def test_every_required_variable_is_logged(self):
        self.assertEqual(REQUIRED, set(re.findall(r"\$[a-z0-9_]+", self.fmt[3])))

    def test_a_line_is_valid_json_whatever_nginx_writes(self):
        # nginx writes "-" for an absent upstream and a list for a retried one.
        sample = {"$upstream_response_time": "0.004, 0.120", "$upstream_status": "502, 200",
                  "$upstream_addr": "-", "$ssl_protocol": ""}
        line = re.sub(r"\$[a-z0-9_]+", lambda m: sample.get(m.group(0), "x"), self.fmt[3])
        row = json.loads(line)
        self.assertEqual(14, len(row))
        self.assertEqual("0.004, 0.120", row["upstream_time"])
        for v in row.values():
            self.assertIsInstance(v, str)

    def test_no_query_string_and_no_request_header_is_logged(self):
        body = self.fmt[3]
        for banned in ("$request_uri", "$args", "$query_string", "$request ", "$is_args",
                       "$arg_", "$http_", "$cookie_", "$sent_http_", "$request_body"):
            self.assertNotIn(banned, body)
        self.assertIn('"path":"$uri"', body)

    def test_it_writes_a_separate_file_outside_the_stock_logrotate_glob(self):
        logs = [d for d in self.dirs if d[0] == "access_log"]
        self.assertEqual([["access_log", request_log.REQUEST_LOG, "edge_requests"]], logs)
        self.assertNotEqual(request_log.COMBINED_LOG, request_log.REQUEST_LOG)
        self.assertFalse(request_log.REQUEST_LOG.endswith(".log"))

    def test_the_combined_log_is_restated_when_nginx_conf_has_none(self):
        # The first explicit access_log replaces nginx's built-in default, so ours alone
        # would end the combined log on an nginx.conf that never declared one.
        for main in ("", "http {\n  # access_log /var/log/nginx/access.log;\n}\n"):
            logs = [d for d in directives(request_log.request_log_conf(main))
                    if d[0] == "access_log"]
            self.assertEqual([["access_log", request_log.COMBINED_LOG],
                              ["access_log", request_log.REQUEST_LOG, "edge_requests"]], logs)


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.nginx = Path(self.tmp.name) / "nginx"
        (self.nginx / "conf.d").mkdir(parents=True)
        (self.nginx / "nginx.conf").write_text(DEBIAN_NGINX_CONF)
        self.target = self.nginx / "conf.d" / request_log.DROPIN_NAME

    def tearDown(self):
        self.tmp.cleanup()

    def test_installs_the_drop_in_and_nothing_else(self):
        self.assertTrue(request_log.install(self.nginx))
        self.assertEqual(request_log.request_log_conf(DEBIAN_NGINX_CONF),
                         self.target.read_text())
        self.assertEqual([request_log.DROPIN_NAME], os.listdir(self.nginx / "conf.d"))
        self.assertEqual(DEBIAN_NGINX_CONF, (self.nginx / "nginx.conf").read_text())

    def test_a_second_install_changes_nothing(self):
        request_log.install(self.nginx)
        before = self.target.stat().st_mtime_ns
        self.assertTrue(request_log.install(self.nginx))
        self.assertEqual(before, self.target.stat().st_mtime_ns)

    def test_it_never_creates_conf_d_and_never_raises(self):
        self.assertFalse(request_log.install(Path(self.tmp.name) / "no-such-nginx"))
        blocker = self.nginx / "conf.d" / request_log.DROPIN_NAME
        blocker.mkdir()                      # a directory where the file must go
        self.assertFalse(request_log.install(self.nginx))


class TemplatesTest(unittest.TestCase):
    """Text checks on the templates (no jinja2 on the runner)."""

    def test_every_proxied_request_carries_the_edge_request_id_upstream(self):
        # every route of every vhost template is rendered by Templates/_route.j2
        src = (CODEBASE / "Templates" / "_route.j2").read_text()
        self.assertEqual(1, src.count("proxy_set_header X-Request-ID $request_id;"))
        for name in ("proxy_https.conf.j2", "proxy_http.conf.j2"):
            src = (CODEBASE / "Templates" / name).read_text()
            self.assertIn('{% include "_route.j2" %}', src, name)

    def test_no_vhost_template_declares_its_own_log(self):
        # A vhost-level access_log would REPLACE both http-level logs for that vhost.
        for t in (CODEBASE / "Templates").glob("*.j2"):
            src = t.read_text()
            self.assertNotIn("access_log", src, t.name)
            self.assertNotIn("log_format", src, t.name)


class LogrotateTest(unittest.TestCase):
    STANZA = CODEBASE / "Setup" / "edge_requests.logrotate"

    def test_the_stanza_is_daily_seven_compressed_for_that_file(self):
        text = "\n".join(l for l in self.STANZA.read_text().splitlines()
                         if not l.strip().startswith("#"))
        self.assertIn(request_log.REQUEST_LOG + " {", text)
        words = text.split()
        for w in ("daily", "compress", "delaycompress", "missingok"):
            self.assertIn(w, words)
        self.assertEqual("7", words[words.index("rotate") + 1])
        self.assertEqual(text.count("{"), text.count("}"))

    def test_host_tuning_installs_it_where_logrotate_d_exists(self):
        root = Path(tempfile.mkdtemp())
        (root / "etc/logrotate.d").mkdir(parents=True)
        env = dict(os.environ, ROOT=str(root), SKIP_APPLY="1")
        script = CODEBASE / "Setup" / "host_tuning.sh"
        for _ in range(2):
            subprocess.run(["bash", str(script)], env=env, check=True)
        self.assertEqual(self.STANZA.read_text(),
                         (root / "etc/logrotate.d/edgegate-requests").read_text())


if __name__ == "__main__":
    unittest.main()
