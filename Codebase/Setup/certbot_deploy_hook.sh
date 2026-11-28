#!/bin/sh
# certbot --deploy-hook (Codebase/ssl_manager.py passes it to every certonly, and certbot
# keeps it in the lineage's renewal conf, so a plain `certbot renew --config-dir ...` runs
# it too): a new or renewed certificate is served only once nginx reloads.
#
# Reloads the RUNNING nginx when its configuration passes `nginx -t`; does nothing when no
# nginx runs (the container entrypoint before nginx starts). EDGEGATE_NGINX_PID overrides
# the pid file (tests).
pidfile="${EDGEGATE_NGINX_PID:-/run/nginx.pid}"
pid=$(cat "$pidfile" 2>/dev/null) || exit 0
[ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || exit 0
nginx -t -q && nginx -s reload
