"""The `$connection_upgrade` variable every proxied location sends upstream as
`Connection` (WebSockets: "upgrade" when the client asked for one, else "close").

A `map` is an http-level directive and a variable may be declared once, while every vhost
is its own file, so -- like the request log's log_format (Codebase/request_log.py) -- it
lives in one shared drop-in, /etc/nginx/conf.d/10-edge-upgrade.conf. Without it a stock
Debian nginx.conf fails `nginx -t` on the first rendered vhost ("unknown
connection_upgrade variable"). An nginx.conf (or another conf.d file) that already
declares the map keeps its own, and the drop-in is left out: a second declaration would
fail `nginx -t` too.

Stdlib only, so the CI runner's bare python3 can test it.
"""
import os
import re
from pathlib import Path

DROPIN_NAME = "10-edge-upgrade.conf"
_DECLARED = re.compile(r"^\s*map\s+\S+\s+\$connection_upgrade\b", re.M)


def upgrade_map_conf():
    return ("# Managed by HL-EdgeGate (Codebase/upgrade_map.py) -- do not hand-edit.\n"
            "map $http_upgrade $connection_upgrade {\n"
            "    default upgrade;\n"
            "    ''      close;\n"
            "}\n")


def declared_elsewhere(nginx_dir):
    """Is $connection_upgrade already declared outside our drop-in (comments ignored)?"""
    nginx_dir = Path(nginx_dir)
    files = [nginx_dir / "nginx.conf"]
    files += [p for p in sorted((nginx_dir / "conf.d").glob("*.conf")) if p.name != DROPIN_NAME]
    for path in files:
        try:
            text = path.read_text()
        except OSError:
            continue
        text = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        if _DECLARED.search(text):
            return True
    return False


def install(nginx_dir=None):
    """Write (or, when nginx.conf declares the map itself, remove) the drop-in. True when
    $connection_upgrade is declared exactly once afterwards. Best-effort like the request
    log: a failure warns and returns False, and `nginx -t` then says what is missing."""
    nginx_dir = Path(nginx_dir or os.environ.get("EDGEGATE_NGINX_DIR") or "/etc/nginx")
    conf_d = nginx_dir / "conf.d"
    if not conf_d.is_dir():
        print(f"[warn] {conf_d} does not exist; $connection_upgrade is not declared by EdgeGate")
        return False
    target = conf_d / DROPIN_NAME
    try:
        if declared_elsewhere(nginx_dir):
            if target.exists():
                target.unlink()
            return True
        text = upgrade_map_conf()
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
        print(f"[warn] could not install {target}: {e}")
        return False
    print(f"Installed the WebSocket upgrade map -> {target}")
    return True
