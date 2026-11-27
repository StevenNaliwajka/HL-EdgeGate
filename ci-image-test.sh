#!/usr/bin/env bash
# Runs the IMAGE CI just built (before it is pushed) the way a host runs it, then proves it is a working edge: the entrypoint renders a site from sites.json
# with THIS image's templates, installs it, passes nginx -t, starts nginx, and a request
# through it reaches a backend; an `edgegate-apply` after a sites.json change re-renders and
# reloads live; and a broken config is refused (no reload). Rootless podman. IMAGE set by CI.
set -euo pipefail
: "${IMAGE:?set by build-image}"
name="edgegate-imagetest-$$"
port=$(( 20000 + RANDOM % 10000 )); bp=$(( 30000 + RANDOM % 10000 ))
d=$(mktemp -d)
cleanup() { podman rm -f "$name" >/dev/null 2>&1 || true; podman unshare rm -rf "$d" 2>/dev/null || rm -rf "$d"; }
# shellcheck disable=SC2154  # rc is assigned inside the trap string
trap 'rc=$?; [ "$rc" = 0 ] || podman logs --tail 60 "$name" 2>&1 | sed "s/^/  | /"; cleanup' EXIT
# two tiny backends INSIDE the edge container's own loopback (python3 is in the image), so
# the test does not depend on how this runner's podman reaches the host
bp2=$(( bp + 1 ))
mkdir -p "$d/Config" "$d/Certs" "$d/le" "$d/errors" "$d/lib" "$d/log"
site() { cat > "$d/Config/sites.json" <<JSON
[{"domain": "app.edge.test", "enable_ssl": false, "internal": false,
  "routes": [{"location": "/", "type": "proxy", "target": "http://127.0.0.1:$1"}]}]
JSON
}
site "$bp"
# the image's own /etc/nginx stands in for the guest's (same Debian package layout)
podman create --name "$name-etc" "$IMAGE" >/dev/null
podman cp "$name-etc:/etc/nginx" "$d/etc-nginx"; podman rm "$name-etc" >/dev/null
# On an SELinux host (Fedora, RHEL) the container cannot read unlabeled bind mounts;
# label=disable leaves the test's temporary directories as they are.
label=()
if command -v selinuxenabled >/dev/null 2>&1 && selinuxenabled; then label=(--security-opt label=disable); fi
podman run -d --log-driver k8s-file --name "$name" -p "127.0.0.1:${port}:80" --read-only \
  ${label[@]+"${label[@]}"} \
  --tmpfs /run --tmpfs /tmp --tmpfs /root/HL-EdgeGate/GeneratedConfs \
  --cap-drop ALL --cap-add NET_BIND_SERVICE --cap-add SETUID --cap-add SETGID --cap-add KILL \
  --cap-add CHOWN --cap-add DAC_OVERRIDE \
  -v "$d/etc-nginx:/etc/nginx" -v "$d/Config:/root/HL-EdgeGate/Config:ro" \
  -v "$d/Certs:/root/HL-EdgeGate/Certs" -v "$d/le:/etc/letsencrypt" \
  -v "$d/errors:/var/www/edge-errors" -v "$d/lib:/var/lib/nginx" -v "$d/log:/var/log/nginx" \
  "$IMAGE" >/dev/null
podman exec -d "$name" sh -c "mkdir -p /tmp/a /tmp/b && echo backend-ok > /tmp/a/index.html && echo backend-two > /tmp/b/index.html && cd /tmp/a && exec python3 -m http.server $bp --bind 127.0.0.1"
podman exec -d "$name" sh -c "sleep 1; cd /tmp/b && exec python3 -m http.server $bp2 --bind 127.0.0.1"
body=$(curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --connect-timeout 2 \
  -H 'Host: app.edge.test' "http://127.0.0.1:${port}/")
[ "$body" = backend-ok ] || { echo "proxy did not reach the backend: $body"; exit 1; }
echo "proxied through the rendered vhost OK"
# the request log: that request is one JSON line naming the vhost, with a path and no query
curl -fsS -o /dev/null -H 'Host: app.edge.test' "http://127.0.0.1:${port}/?token=SECRET-IN-QUERY"
podman exec "$name" cat /var/log/nginx/edge_requests.jsonl | python3 -c '
import json, sys
rows = [json.loads(l) for l in sys.stdin if l.strip()]
assert rows, "the request log is empty"
r = rows[-1]
assert r["host"] == "app.edge.test" and r["status"] == "200" and r["path"] == "/", r
assert float(r["request_time"]) >= 0 and r["upstream_addr"] and len(r["request_id"]) == 32, r
assert "SECRET-IN-QUERY" not in json.dumps(rows), "a query string reached the request log"
' || { echo "request log missing or malformed"; exit 1; }
podman exec "$name" test -s /var/log/nginx/access.log || { echo "the combined access log stopped"; exit 1; }
podman exec "$name" logrotate -d -s /tmp/lr.status /root/HL-EdgeGate/Codebase/Setup/edge_requests.logrotate >/dev/null 2>&1 \
  || { echo "the request log logrotate stanza does not parse"; exit 1; }
echo "request log OK"
podman exec "$name" test -L /etc/nginx/sites-enabled/app.edge.test.conf || { echo "vhost not installed"; exit 1; }
[ -f "$d/errors/50x.html" ] || { echo "error pages not installed"; exit 1; }
podman exec "$name" edgegate-health || { echo "HEALTHCHECK failed"; exit 1; }
# a live re-render + reload: point the site at the second backend, apply, and see it served
site "$bp2"
podman exec "$name" edgegate-apply
# a reload is asynchronous (new workers take over gracefully): give it a few seconds
got=""; for _ in $(seq 1 20); do
  got=$(curl -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/" || true)
  [ "$got" = backend-two ] && break; sleep 0.5
done
[ "$got" = backend-two ] || { echo "apply did not re-render + reload (got: $got)"; podman exec "$name" grep proxy_pass /etc/nginx/sites-enabled/app.edge.test.conf; exit 1; }
echo "re-render + reload OK"
site "$bp"; podman exec "$name" edgegate-apply >/dev/null; sleep 2
# a config that fails nginx -t is refused and the running edge keeps serving
printf 'this is not nginx;\n' > "$d/etc-nginx/conf.d/zz-broken.conf"
if podman exec "$name" edgegate-apply >/dev/null 2>&1; then echo "apply reloaded a broken config"; exit 1; fi
# ...and the vhosts installed before it are put back, not left half-replaced
podman exec "$name" test -L /etc/nginx/sites-enabled/app.edge.test.conf || { echo "a refused apply left no vhost"; exit 1; }
rm -f "$d/etc-nginx/conf.d/zz-broken.conf"
[ "$(curl -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/")" = backend-ok ] || { echo "edge stopped serving"; exit 1; }
sha="${CI_COMMIT_SHA:-${GITHUB_SHA:-}}"
if [ -n "$sha" ]; then
  b=$(podman exec "$name" cat /etc/edgegate-build)
  [ "$b" = "$sha" ] || { echo "image reports build $b, built from $sha"; exit 1; }
fi
podman exec "$name" nginx -V 2>&1 | grep -q 'http_auth_request_module' || { echo "nginx lacks auth_request"; exit 1; }
# a host's nginx.conf loads modules-enabled/*.conf: every module package a host has must
# be in the image too (libnginx-mod-stream, say), or nginx -t fails on the mounted tree
podman exec "$name" test -f /usr/share/nginx/modules-available/mod-stream.conf || { echo "libnginx-mod-stream missing"; exit 1; }
podman exec "$name" certbot --version
podman exec "$name" python3 -c 'import certbot_dns_cloudflare, jinja2' || { echo "renderer deps missing"; exit 1; }
echo "image test OK"
