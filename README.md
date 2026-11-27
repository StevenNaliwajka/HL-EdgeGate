# HL-EdgeGate

A reverse proxy for a homelab's public sites, driven by one JSON file. You describe each site in `Config/sites.json`. EdgeGate renders an nginx vhost for each one from Jinja2 templates, gets and renews its certificates with certbot (DNS-01 through Cloudflare or Porkbun, or HTTP-01), checks the result with `nginx -t`, and reloads. A config that fails the check is never loaded, so a bad edit can't take your sites down.

It runs natively on a Debian or Ubuntu host, or as one container with host networking.

## What a site can do

- **Proxy or serve files.** `proxy` routes pass to a backend (`http://` or `https://`) with WebSockets, `X-Real-IP` and `X-Request-ID`. `host` routes serve a directory.
- **Keep the internal ones internal.** `"internal": true` on a site, or on one route, admits only your LAN and VPN subnets. `vpn_only` admits only the VPN.
- **Sign-in gates.** `auth_min` puts a route behind your own auth service via nginx `auth_request` (see [Sign-in gates](#sign-in-gates)). Gates combine with the address allowlist as AND by default, or as OR with `satisfy_any`.
- **Several replicas** behind one route, round robin, with no lost request when one restarts (see [Replicas](#a-route-served-by-several-replicas)).
- **Branded error pages** for the errors nginx itself produces (502/503/504, the allowlist 403, a sign-in 403). A backend's own errors and JSON bodies pass through untouched.
- **Canonical names.** `www.` and the bare name both get a cert. One 301s to the other: to the bare name with `"canonical": "apex"`, which keeps POSTs from apps and payment webhooks working.
- **A structured request log**: one JSON line per request, without query strings or headers (see [Request log](#request-log)).
- **Host tuning** on the native path: BBR, raised `worker_connections` and fd limits, re-applied on every run.

## Quick start (native)

On Debian 12 or Ubuntu 22.04 and later, as root:

```bash
git clone https://github.com/StevenNaliwajka/HL-EdgeGate /root/HL-EdgeGate
cd /root/HL-EdgeGate
./setup.sh                 # nginx, certbot, a .venv with jinja2
./configure.sh             # writes an example Config/sites.json, picks DNS plugins
$EDITOR Config/sites.json
./run.sh --dry-run         # render + certbot staging, install nothing
./run.sh                   # render, get certs, install, nginx -t, reload
./status.sh                # what's installed and serving
```

Rendered vhosts name certificates by absolute path under the checkout (`<checkout>/Certs/<site>/`). Keep the checkout where you first ran it, or re-run `./run.sh` after you move it.

For DNS-01, put your provider's credentials in `Config/cloudflare.ini` or `Config/porkbun.ini` (`chmod 600`). A site can point at its own file with `"dns_credentials"`, for example a second Cloudflare account.

## Quick start (container)

The image holds Debian's nginx, the renderer, and certbot with the Cloudflare plugin. Your config, certificates and `/etc/nginx` stay on the host and are mounted in (see `compose.yml`).

```bash
podman build -t hl-edgegate .            # or docker build
mkdir -p /srv/docker/hl-edgegate && cp compose.yml /srv/docker/hl-edgegate/
echo "IMAGE=localhost/hl-edgegate" > /srv/docker/hl-edgegate/.env
cd /srv/docker/hl-edgegate && docker compose up -d
docker exec hl-edgegate-edgegate-1 edgegate-apply            # = ./run.sh, after a sites.json change
docker exec hl-edgegate-edgegate-1 edgegate-apply --dry-run  # certbot staging
docker exec hl-edgegate-edgegate-1 edgegate-health --serve   # every name answers TLS with a valid cert
```

At start the container renders from `Config/sites.json` with the image's own templates. If the render fails, it serves the last config that passed `nginx -t`. Run `edgegate-apply` daily (from a systemd timer or cron) to renew certificates. Once `/srv/docker/hl-edgegate/.env` exists, `./run.sh` on that host hands off to the container, so it never renders with an older checkout's templates.

`ci-image-test.sh` checks a built image end to end with rootless podman: it renders a site, proxies a request through it, re-renders and reloads live, and confirms a broken config is refused.

## Config/sites.json

A list of sites:

```json
[
  {
    "domain": "example.com",
    "subdomains": ["www"],
    "enable_ssl": true,
    "cert_plugin": "dns-01",
    "dns_provider": "cloudflare",
    "cert_email": "admin@example.com",
    "routes": [
      {"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"},
      {"location": "/admin", "type": "proxy", "target": "http://192.0.2.10:9000",
       "internal": true},
      {"location": "/files", "type": "host", "target": "/var/www/files"}
    ]
  },
  {
    "domain": "git.example.com",
    "internal": true,
    "lan_allow": ["192.168.20.0/24"],
    "vpn_allow": ["10.8.0.0/24"],
    "routes": [{"location": "/", "type": "proxy", "target": "http://192.0.2.20:80"}]
  }
]
```

| Site key | Meaning |
|---|---|
| `domain` | The vhost's name. |
| `routes` | `location`, `type` (`proxy` or `host`), `target`, plus the route keys below. |
| `enable_ssl`, `cert_plugin`, `dns_provider`, `cert_email` | Certificates: `dns-01` (`cloudflare`, `porkbun`) or `http-01`. |
| `use_wildcard`, `dns_credentials` | A wildcard cert; a per-site credentials file. |
| `canonical` | `"apex"`: `www.` redirects to the bare name instead of the other way round. |
| `internal` | Only `lan_allow` and `vpn_allow` reach the whole site. |
| `lan_allow` | The LAN subnets an internal site or route admits. Default: all private ranges. Narrow it to the subnets you trust: a /16 often holds guest Wi-Fi and phones too. |
| `vpn_allow` | Your VPN subnets, admitted to internal and `vpn_only` routes. Default: none. |
| `vpn_user_range` | A part of the VPN for per-user peers, denied unless a route sets `vpn_users`. |
| `accounts_upstream` | `host:port` of the auth service the sign-in gates ask. Default `127.0.0.1:8087`. |

| Route key | Meaning |
|---|---|
| `internal` | This route only: LAN and VPN. |
| `vpn_only` | VPN only (`vpn_allow`, or the route's own `vpn_allow` list). |
| `vpn_users` | Let `vpn_user_range` in here. |
| `auth_min` | `member`, `mgmt`, or `org:<service>`: the sign-in gate. |
| `satisfy_any` | The address allowlist OR the gate, instead of both. |
| `targets` | Several replicas (below). |
| `read_auth` | `{"allow": [...], "basic": "Basic ..."}`: a read-only git credential the edge adds to a clone or fetch from those addresses. A push is passed through exactly as it came. |

## Sign-in gates

A route with `auth_min` sends a subrequest to `accounts_upstream` before each request:

```
GET /account/api/verify?min=member              (auth_min: member)
GET /account/api/verify?min=mgmt                (auth_min: mgmt)
GET /account/api/verify?min=member&service=pcb  (auth_min: org:pcb)
```

Your service answers **2xx** to let the request through, **401** to send the visitor to `https://<site>/accounts?from=<path>` to sign in, or **403** to refuse. On a 2xx, the edge copies `X-Account-Email`, `-Name`, `-Role`, `-Orgs`, `-Org-Roles` and `-MFA` from the answer to the backend. On an ungated route, the edge clears those headers from the request, so a client can't make them up.

## A route served by several replicas

```json
{"location": "/api", "type": "proxy",
 "target": "http://192.0.2.17:8086",
 "targets": ["http://192.0.2.17:8086", "http://192.0.2.18:8086"]}
```

`targets` becomes an nginx `upstream`. It takes two or more distinct origins of one scheme (`scheme://host[:port]`, no path). Requests go round robin, with no stickiness.

- **A stopped replica costs no request.** A member that refuses, resets or times out hands that request to the next member.
- **Nothing is remembered** (`max_fails=0`). With nginx's failure accounting, two replicas restarted one after the other (a rolling deploy) left "no live upstreams" and 502s.
- **Unsafe requests are never sent twice.** A POST that already reached a replica isn't retried.
- **A replica that accepts connections but never answers is not detected.**
- **Keep `target` as the first entry.** A list that can't be a pool is reported (`[POOL-IGNORED]`) and served by `target` alone.

## Request log

Every request is also written to `/var/log/nginx/edge_requests.jsonl` as one JSON line, alongside nginx's usual `access.log`. A line holds the time, host, method, path (`$uri`), status, bytes, request and upstream times, upstream status and address, TLS protocol, client address, and `request_id`.

- **Never logged:** the query string, since tokens travel there. No request headers either: no cookies, no `Authorization`.
- **`request_id`** is also sent upstream as `X-Request-ID`, so a line can be matched to a backend's log.
- **Rotation** is daily, with seven files kept (`Codebase/Setup/edge_requests.logrotate`).
- **Limit:** when nginx answers through an `error_page`, `path` is the error page rather than the path asked for.

## Layout

```
Codebase/
  build_nginx.py    sites.json -> GeneratedConfs/*.conf
  route_rules.py    the decisions the templates must not make themselves (gates, pools, read_auth)
  ssl_manager.py    certbot per site, symlinks the certs
  request_log.py    the JSON request log drop-in
  Templates/        host/proxy x http/https
  Static/           the edge's error pages
  Setup/            host install helpers, host tuning, logrotate
  Tests/            pytest
docker/             the container's entrypoint, edgegate-apply, edgegate-health
run.sh, setup.sh, configure.sh, status.sh, stop.sh, test.sh
```

`Config/`, `Certs/` and `GeneratedConfs/` are git-ignored.

## Tests

```bash
./test.sh                  # makes .venv with pytest + jinja2, runs the suite
```

The tests render the real templates and read the output: allowlists, gate order, error pages, pools, canonical redirects, the request log, and certbot commands. Without jinja2 the render tests skip. Without pytest, `ci-test.sh` runs the tests that need only the standard library.

## License

MIT
