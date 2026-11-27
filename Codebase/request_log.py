"""The edge's structured request log: one JSON object per request, beside the combined log.

nginx's default `combined` access log carries no vhost, no request time and no upstream
time, so nothing could say which SITE is slow or failing. This module owns the answer:

  * REQUEST_LOG       /var/log/nginx/edge_requests.jsonl, one JSON line per request
  * request_log_conf  the http-level drop-in (log_format + access_log) that writes it
  * install           puts that drop-in at /etc/nginx/conf.d/10-edge-requests.conf

It is a SECOND log. /var/log/nginx/access.log keeps its format and its readers.

Why a drop-in and not the vhost templates: `log_format` is an http-level directive and a
name may be declared once, while every vhost is its own file. One shared file is the only
place it can live, and it depends on nothing a vhost defines.

Why .jsonl and not .log: the guest's stock /etc/logrotate.d/nginx rotates
/var/log/nginx/*.log. A second stanza for a file that glob already matches is a duplicate
entry to logrotate, so this file stays outside the glob and has its own stanza
(Codebase/Setup/edge_requests.logrotate: daily, keep 7, compress).

What is logged, and what is deliberately not:
  * `path` is $uri: the path only. The query string ($args, $request_uri) is never
    logged, because tokens travel in query strings (password resets, signed links).
  * No request header is logged: no cookie, no Authorization, no user agent, no referrer.
  * `remote_addr` is kept; the combined log beside it has always recorded it.
  * `request_id` is nginx's own $request_id, which the proxy templates also send
    upstream as X-Request-ID, so an edge line can be joined to an app's own log.

Every value is a quoted string (`escape=json` escapes whatever a client sent): nginx
writes "-" or a comma-separated list for the upstream fields, which is not a JSON number.

Stdlib only, so the CI runner's bare python3 can test it.
"""
import os
import re
from pathlib import Path

REQUEST_LOG = "/var/log/nginx/edge_requests.jsonl"
COMBINED_LOG = "/var/log/nginx/access.log"
FORMAT_NAME = "edge_requests"
DROPIN_NAME = "10-edge-requests.conf"

# (json key, nginx variable), in the order they are written.
FIELDS = (
    ("time", "$time_iso8601"),
    ("host", "$host"),
    ("server_name", "$server_name"),
    ("method", "$request_method"),
    ("path", "$uri"),
    ("status", "$status"),
    ("bytes", "$body_bytes_sent"),
    ("request_time", "$request_time"),
    ("upstream_time", "$upstream_response_time"),
    ("upstream_status", "$upstream_status"),
    ("upstream_addr", "$upstream_addr"),
    ("ssl_protocol", "$ssl_protocol"),
    ("remote_addr", "$remote_addr"),
    ("request_id", "$request_id"),
)


def log_format_line():
    """The one `log_format` directive, on one line."""
    body = ",".join('"%s":"%s"' % (k, v) for k, v in FIELDS)
    return "log_format %s escape=json '{%s}';" % (FORMAT_NAME, body)


def has_http_access_log(nginx_conf_text):
    """Does nginx.conf itself declare an access_log (ignoring comments)?

    It matters because access_log directives on one level ADD UP, but the first explicit
    one replaces nginx's built-in default. Debian's nginx.conf declares the combined log
    explicitly, so adding ours beside it changes nothing about that log. On an nginx.conf
    with no access_log at all, ours alone would silently END the combined log, so the
    drop-in then declares the combined log as well.
    """
    for line in (nginx_conf_text or "").splitlines():
        if re.match(r"\s*access_log\s", line.split("#", 1)[0]):
            return True
    return False


def request_log_conf(nginx_conf_text=""):
    """The text of the http-level drop-in."""
    lines = [
        "# Managed by HL-EdgeGate (Codebase/request_log.py) -- do not hand-edit.",
        "# One JSON line per request, BESIDE the combined access log. The path has no",
        "# query string and no request header is logged.",
        log_format_line(),
    ]
    if not has_http_access_log(nginx_conf_text):
        lines.append("# nginx.conf declares no access_log: keep the combined log explicitly.")
        lines.append("access_log %s;" % COMBINED_LOG)
    lines.append("access_log %s %s;" % (REQUEST_LOG, FORMAT_NAME))
    return "\n".join(lines) + "\n"


def install(nginx_dir=None):
    """Write the drop-in into <nginx_dir>/conf.d. True when it is in place.

    Best-effort, like the error pages: a failure warns and returns False. Nothing a vhost
    renders depends on this file, so a missing drop-in costs the request log and nothing
    else. The conf.d directory is never created here: where it does not exist, nginx.conf
    is not including it either.
    """
    nginx_dir = Path(nginx_dir or os.environ.get("EDGEGATE_NGINX_DIR") or "/etc/nginx")
    conf_d = nginx_dir / "conf.d"
    if not conf_d.is_dir():
        print(f"[warn] {conf_d} does not exist; the request log is not configured")
        return False
    try:
        try:
            main = (nginx_dir / "nginx.conf").read_text()
        except OSError:
            main = ""
        text = request_log_conf(main)
        target = conf_d / DROPIN_NAME
        try:
            if target.read_text() == text:
                return True
        except OSError:
            pass
        tmp = conf_d / (DROPIN_NAME + ".tmp")
        tmp.write_text(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except OSError as e:
        try:
            (conf_d / (DROPIN_NAME + ".tmp")).unlink()
        except OSError:
            pass
        print(f"[warn] could not install the request log drop-in in {conf_d}: {e}")
        return False
    print(f"Installed request log format -> {target} (writes {REQUEST_LOG})")
    return True
