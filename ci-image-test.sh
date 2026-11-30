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
# The client. Normally curl from here to the port the edge publishes on this host's loopback.
# When podman runs elsewhere (CONTAINER_HOST: a GitHub runner container driving its host's
# podman, behind a fence that keeps jobs off the host's loopback) that port is not on this
# loopback, so the same requests go from a curl container in the edge container's own network:
# nginx sees them from 127.0.0.1 either way, as through rootless podman's published port.
CURL_IMAGE="${CURL_IMAGE:-docker.io/curlimages/curl:8.11.1}"
hc() {
  if [ -z "${CONTAINER_HOST:-}" ]; then curl "$@"; return; fi
  podman run --rm --network "container:$name" "$CURL_IMAGE" curl "${@//127.0.0.1:${port}/127.0.0.1:80}"
}
if [ -n "${CONTAINER_HOST:-}" ]; then podman pull -q "$CURL_IMAGE" >/dev/null; fi
# two tiny backends INSIDE the edge container's own loopback (python3 is in the image), so
# the test does not depend on how this runner's podman reaches the host
bp2=$(( bp + 1 )); bp3=$(( bp + 2 ))
mkdir -p "$d/Config" "$d/Certs" "$d/le" "$d/errors" "$d/lib" "$d/log"
site() { cat > "$d/Config/sites.json" <<JSON
[{"domain": "app.edge.test", "enable_ssl": false, "internal": false,
  "routes": [{"location": "/hdr/", "type": "proxy", "target": "http://127.0.0.1:$bp3"},
             {"location": "/", "type": "proxy", "target": "http://127.0.0.1:$1"}]}]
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
  --tmpfs /run --tmpfs /tmp --tmpfs /root/HL-EdgeGate/GeneratedConfs --tmpfs /var/www/edge-acme \
  --cap-drop ALL --cap-add NET_BIND_SERVICE --cap-add SETUID --cap-add SETGID --cap-add KILL \
  --cap-add CHOWN --cap-add DAC_OVERRIDE \
  -v "$d/etc-nginx:/etc/nginx" -v "$d/Config:/root/HL-EdgeGate/Config:ro" \
  -v "$d/Certs:/root/HL-EdgeGate/Certs" -v "$d/le:/etc/letsencrypt" \
  -v "$d/errors:/var/www/edge-errors" -v "$d/lib:/var/lib/nginx" -v "$d/log:/var/log/nginx" \
  "$IMAGE" >/dev/null
podman exec -d "$name" sh -c "mkdir -p /tmp/a /tmp/b && echo backend-ok > /tmp/a/index.html && echo backend-two > /tmp/b/index.html && cd /tmp/a && exec python3 -m http.server $bp --bind 127.0.0.1"
podman exec -d "$name" sh -c "sleep 1; cd /tmp/b && exec python3 -m http.server $bp2 --bind 127.0.0.1"
body=$(hc -fsS --retry 30 --retry-delay 1 --retry-all-errors --connect-timeout 2 \
  -H 'Host: app.edge.test' "http://127.0.0.1:${port}/")
[ "$body" = backend-ok ] || { echo "proxy did not reach the backend: $body"; exit 1; }
echo "proxied through the rendered vhost OK"
# the Server header names no version (a proxied 200 and a proxied 404; nginx answers with its own)
for path in / /nosuch-but-proxied/; do
  srv=$(hc -sS -o /dev/null -D - -H 'Host: app.edge.test' "http://127.0.0.1:${port}${path}" \
    | tr -d '\r' | sed -n 's/^[Ss]erver: //p')
  [ "$srv" = nginx ] || { echo "the edge names its version: Server: $srv ($path)"; exit 1; }
done
echo "server_tokens off OK"
# a backend that answers with the forwarding headers it was handed: the edge must state its
# own name and port and drop a client's claim
podman exec -d "$name" python3 -c "
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = '|'.join(str(self.headers.get(k)) for k in ('X-Forwarded-Host', 'X-Forwarded-Port', 'X-Forwarded-Prefix', 'Forwarded', 'X-Forwarded-Proto')).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.HTTPServer(('127.0.0.1', $bp3), H).serve_forever()"
fwd=$(hc -fsS --retry 10 --retry-delay 1 --retry-all-errors -H 'Host: app.edge.test' \
  -H 'X-Forwarded-Host: forged.invalid' -H 'X-Forwarded-Port: 4443' -H 'X-Forwarded-Prefix: /evil' \
  -H 'X-Forwarded-Proto: https' -H 'Forwarded: host=forged.invalid' "http://127.0.0.1:${port}/hdr/")
[ "$fwd" = "app.edge.test|80|None|None|http" ] || { echo "the edge passed a client's forwarding headers on: $fwd"; exit 1; }
echo "forwarding headers are the edge's own OK"
# the request log: that request is one JSON line naming the vhost, with a path and no query
hc -fsS -o /dev/null -H 'Host: app.edge.test' "http://127.0.0.1:${port}/?token=SECRET-IN-QUERY"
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
  got=$(hc -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/" || true)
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
[ "$(hc -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/")" = backend-ok ] || { echo "edge stopped serving"; exit 1; }
# Every template and route type through the real nginx: a plain-HTTP site mixing proxy, host
# and redirect routes, a plain-HTTP site whose root route is host, and an HTTPS site (an apex,
# so both names) whose root route is host. edgegate-apply only reloads what passes nginx -t.
podman exec "$name" sh -c 'mkdir -p /tmp/www/site /tmp/www/files /tmp/www/tls &&
  echo site-ok > /tmp/www/site/index.html && echo file-ok > /tmp/www/files/f.txt &&
  echo tls-ok > /tmp/www/tls/index.html'
podman exec "$name" sh -c 'c=/root/HL-EdgeGate/Certs/tls.test/live/tls.test && mkdir -p $c &&
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj /CN=tls.test \
    -keyout $c/privkey.pem -out $c/fullchain.pem 2>/dev/null'
cat > "$d/Config/sites.json" <<JSON
[{"domain": "app.edge.test", "enable_ssl": false, "internal": false,
  "routes": [{"location": "/", "type": "proxy", "target": "http://127.0.0.1:$bp"},
             {"location": "/files", "type": "host", "target": "/tmp/www/files"},
             {"location": "/old", "type": "redirect", "target": "https://example.org"}]},
 {"domain": "static.edge.test", "enable_ssl": false, "internal": false,
  "routes": [{"location": "/", "type": "host", "target": "/tmp/www/site"}]},
 {"domain": "tls.test", "enable_ssl": true, "internal": false,
  "routes": [{"location": "/", "type": "host", "target": "/tmp/www/tls"},
             {"location": "/api/", "type": "proxy", "target": "http://127.0.0.1:$bp/"},
             {"location": "/old", "type": "redirect", "target": "https://example.org"}]}]
JSON
podman exec "$name" edgegate-apply >/dev/null || { echo "host/proxy/redirect vhosts fail nginx -t"; exit 1; }
podman exec "$name" nginx -t 2>/dev/null || { echo "nginx -t fails on the rendered vhosts"; exit 1; }
for f in app.edge.test static.edge.test tls.test; do
  podman exec "$name" test -L "/etc/nginx/sites-enabled/$f.conf" || { echo "$f not installed"; exit 1; }
done
get() { hc -sS -o /dev/null -w '%{http_code} %{redirect_url}' -H "Host: $1" "http://127.0.0.1:${port}$2"; }
got=""; for _ in $(seq 1 20); do
  got=$(hc -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/files/f.txt" || true)
  [ "$got" = file-ok ] && break; sleep 0.5
done
[ "$got" = file-ok ] || { echo "a host sub-route did not serve its directory: $got"; exit 1; }
[ "$(get app.edge.test /files)" = "301 http://app.edge.test:${port}/files/" ] \
  || [ "$(get app.edge.test /files)" = "301 http://app.edge.test/files/" ] \
  || { echo "/files is not sent to /files/: $(get app.edge.test /files)"; exit 1; }
[ "$(get app.edge.test '/old/x?y=1')" = "301 https://example.org/old/x?y=1" ] \
  || { echo "a redirect route: $(get app.edge.test '/old/x?y=1')"; exit 1; }
[ "$(hc -fsS -H 'Host: app.edge.test' "http://127.0.0.1:${port}/")" = backend-ok ] || { echo "the proxy root route"; exit 1; }
[ "$(hc -fsS -H 'Host: static.edge.test' "http://127.0.0.1:${port}/")" = site-ok ] || { echo "a host root route"; exit 1; }
# the HTTPS host site, asked inside the container (only port 80 is published)
tls=$(podman exec "$name" python3 -c '
import socket, ssl
ctx = ssl._create_unverified_context()
for path in ("/", "/api/"):
    s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", 443), 5), server_hostname="www.tls.test")
    s.sendall(("GET %s HTTP/1.0\r\nHost: www.tls.test\r\n\r\n" % path).encode())
    data = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    print(head.split()[1].decode(), body.decode().strip())
')
[ "$tls" = "$(printf '200 tls-ok\n200 backend-ok')" ] || { echo "the HTTPS host site: $tls"; exit 1; }
echo "host, proxy and redirect routes in every template OK"
# A brand-new HTTPS site on HTTP-01, with nginx running: the first pass installs its
# challenge location, the reload puts it live, and the second pass asks "certbot" -- here a
# stand-in that does what the CA does: write a token under the webroot, fetch it from nginx
# on port 80 for every name, and only then issue (a self-signed cert).
podman exec -i "$name" sh -c 'mkdir -p /tmp/fakebin && cat > /tmp/fakebin/certbot && chmod 755 /tmp/fakebin/certbot' <<'PY'
#!/usr/bin/python3
import http.client, os, secrets, subprocess, sys
a = sys.argv[1:]
opt = lambda k: a[a.index(k) + 1]
webroot, cfg, name = opt("--webroot-path"), opt("--config-dir"), opt("--cert-name")
tok = secrets.token_hex(8)
os.makedirs(os.path.join(webroot, ".well-known/acme-challenge"), exist_ok=True)
with open(os.path.join(webroot, ".well-known/acme-challenge", tok), "w") as f:
    f.write(tok + ".thumb")
for dom in [a[i + 1] for i, x in enumerate(a) if x == "-d"]:
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=5)
    c.request("GET", "/.well-known/acme-challenge/" + tok, headers={"Host": dom})
    r = c.getresponse(); body = r.read().decode()
    if r.status != 200 or body != tok + ".thumb":
        sys.exit("challenge for %s: %s %r" % (dom, r.status, body))
live = os.path.join(cfg, "live", name); os.makedirs(live, exist_ok=True)
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "365",
                "-subj", "/CN=" + name, "-keyout", live + "/privkey.pem", "-out", live + "/fullchain.pem"],
               check=True, capture_output=True)
open("/tmp/fakebin/issued", "a").write(name + "\n")
PY
python3 - "$d/Config/sites.json" <<'PY'
import json, sys
sites = json.load(open(sys.argv[1]))
sites.append({"domain": "new.edge.test", "enable_ssl": True, "internal": False,
              "cert_plugin": "http-01", "cert_email": "admin@example.com",
              "routes": [{"location": "/", "type": "host", "target": "/tmp/www/site"}]})
json.dump(sites, open(sys.argv[1], "w"))
PY
out=$(podman exec -e PATH=/tmp/fakebin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  "$name" edgegate-apply 2>&1) || { echo "$out" | tail -n 30; echo "the HTTP-01 apply failed"; exit 1; }
echo "$out" | grep -q "HTTP-01: nginx now answers the challenge for: new.edge.test" \
  || { echo "$out" | tail -n 30; echo "no second pass for the new HTTP-01 site"; exit 1; }
[ "$(podman exec "$name" cat /tmp/fakebin/issued)" = new.edge.test ] || { echo "no certificate issued"; exit 1; }
podman exec "$name" grep -q 'listen 443 ssl' /etc/nginx/sites-enabled/new.edge.test.conf \
  || { echo "the new HTTP-01 site has no HTTPS server after its certificate"; exit 1; }
echo "HTTP-01 with nginx running, first certificate of a new site OK"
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
