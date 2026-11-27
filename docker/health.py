#!/usr/bin/env python3
"""EdgeGate container health.

    edgegate-health            the HEALTHCHECK: nginx master alive and the config valid
    edgegate-health --serve    also: every vhost's name answers TLS on 127.0.0.1:443 with a
                               certificate that VERIFIES for that name and has >= 7 days left
                               (the CI deploy's HEALTH_CMD; what a visitor needs)

Names come from the installed vhosts (server_name of every sites-enabled conf that listens
on 443), so the check follows whatever sites.json routes."""
import glob
import os
import re
import socket
import ssl
import subprocess
import sys
import time


def master_alive():
    try:
        pid = int(open("/run/nginx.pid").read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def names():
    out = set()
    for f in glob.glob("/etc/nginx/sites-enabled/*.conf"):
        txt = open(f, errors="replace").read()
        for block in re.split(r"\n\s*server\s*\{", txt):
            if re.search(r"listen\s+[^;]*443", block):
                for m in re.finditer(r"server_name\s+([^;]+);", block):
                    for n in m.group(1).split():
                        if n not in ("_", "") and "*" not in n and not n.startswith("~"):
                            out.add(n)
    return sorted(out)


def check_tls(name, ctx):
    with socket.create_connection(("127.0.0.1", 443), timeout=5) as s:
        with ctx.wrap_socket(s, server_hostname=name) as t:
            cert = t.getpeercert()
    left = ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()
    if left < 7 * 86400:
        raise RuntimeError("certificate expires in %.1f days" % (left / 86400))


def main(argv):
    if not master_alive():
        print("nginx master is not running", file=sys.stderr)
        return 1
    if subprocess.run(["nginx", "-t", "-q"], capture_output=True).returncode != 0:
        print("nginx -t fails", file=sys.stderr)
        return 1
    if "--serve" not in argv:
        return 0
    ctx = ssl.create_default_context()
    bad = []
    ns = names()
    for n in ns:
        try:
            check_tls(n, ctx)
        except Exception as e:  # noqa: BLE001
            bad.append("%s: %s" % (n, e))
    if not ns:
        print("no TLS vhost installed", file=sys.stderr)
        return 1
    for b in bad:
        print("TLS FAIL " + b, file=sys.stderr)
    print("%d/%d served names answer TLS with a valid certificate" % (len(ns) - len(bad), len(ns)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
