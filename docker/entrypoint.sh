#!/bin/bash
# EdgeGate container start: apply the configuration this image carries (render + certs +
# install + nginx -t, no reload), then run nginx in the foreground.
#
# A failed apply must not take the public edge down by itself: if it fails but the
# configuration ALREADY on the guest passes `nginx -t` (the last good render), nginx starts on
# that and the failure is logged loudly; the deploy's health check (every served name must
# answer TLS with a valid certificate) still decides whether this image stays. If even the
# existing configuration does not pass, the container exits and the deploy rolls back.
set -uo pipefail
# An explicit command (`docker run IMAGE nginx -V`) runs as given.
if [ "$#" -gt 0 ]; then exec "$@"; fi
if ! edgegate-apply --no-reload; then
  echo "!! edgegate-apply FAILED -- starting nginx on the configuration already installed" >&2
  nginx -t || { echo "!! and that configuration does not pass nginx -t either: exiting" >&2; exit 1; }
fi
# The guest's logrotate still rotates /var/log/nginx/*.log, but its postrotate signals the
# (disabled) native unit. Reopen the logs hourly from here so a rotated file is let go of
# within the hour (the package rotates with delaycompress, so nothing written meanwhile is
# lost or compressed under nginx).
#
# The request log (Codebase/request_log.py, /var/log/nginx/edge_requests.jsonl) is NOT in
# that glob, so it is rotated from here with the stanza this image carries: daily, keep 7,
# compressed. logrotate decides whether a day has passed; its state lives in the mounted
# /var/lib/nginx, so a redeploy does not forget the last rotation.
( while sleep 3600; do
    nginx -s reopen 2>/dev/null || true
    logrotate -s /var/lib/nginx/edge-requests.logrotate.status \
      /root/HL-EdgeGate/Codebase/Setup/edge_requests.logrotate || true
  done ) &
# A new HTTP-01 site: the apply above installed its challenge location but could not ask
# for the certificate before nginx served it. Once nginx is up, apply again (which asks).
if [ -s /root/HL-EdgeGate/GeneratedConfs/.acme-pending ]; then
  ( for _ in $(seq 1 60); do [ -s /run/nginx.pid ] && break; sleep 1; done
    edgegate-apply || echo "!! the HTTP-01 pass after start failed; the next edgegate-apply retries" >&2 ) &
fi
exec nginx -g 'daemon off;'
