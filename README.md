# HL-EdgeGate

A reverse proxy for a homelab's public sites, driven by one JSON file. You describe each site in `Config/sites.json`. EdgeGate renders an nginx vhost for each one from Jinja2 templates, gets and renews its certificates with certbot (DNS-01 through Cloudflare or Porkbun, or HTTP-01), checks the result with `nginx -t`, and reloads. A config that fails the check is never loaded, so a bad edit can't take your sites down.

It runs natively on a Debian or Ubuntu host, or as one container with host networking.

## What a site can do

- **Proxy, serve files, or redirect.** `proxy` routes pass to a backend (`http://` or `https://`) with WebSockets, `X-Real-IP`, `X-Forwarded-*` and `X-Request-ID`. `host` routes serve a directory. `redirect` routes 301 a path to another origin. A site can mix all three.
- **Keep the internal ones internal.** `"internal": true` on a site, or on one route, admits only your LAN and VPN subnets. `vpn_only` admits only the VPN. Both work on HTTPS and plain-HTTP sites (see [Access keys](#access-keys)).
- **Sign-in gates.** `auth_min` puts a route behind your own auth service via nginx `auth_request` (see [Sign-in gates](#sign-in-gates)). Gates combine with the address allowlist as AND by default, or as OR with `satisfy_any`.
- **Several replicas** behind one route, round robin, with no lost request when one restarts (see [Replicas](#a-route-served-by-several-replicas)).
- **Forwarding headers are the edge's own.** `X-Forwarded-Host`, `-Port`, `-Proto` and `-For` are set by the edge. A client's `Forwarded` and `X-Forwarded-Prefix` are dropped. `server_tokens off` everywhere.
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

For DNS-01, `./configure.sh` installs the certbot plugin for Cloudflare or Porkbun into `.venv` and writes its credentials to `Config/cloudflare.ini` or `Config/porkbun.ini` (`chmod 600`). A site can point at its own file with `"dns_credentials"`, for example a second Cloudflare account.

### Certificates and renewal (native)

Each site's certificates live in their own certbot tree, `Certs/<site>/`, which the system's `certbot renew` timer does not read. **Renewal is `./run.sh`**: every run checks each certificate and runs certbot for any that expires within 30 days. Run it daily:

```bash
# /etc/cron.d/edgegate
17 4 * * * root cd /root/HL-EdgeGate && ./run.sh >> /var/log/edgegate-run.log 2>&1
```

Every certbot call also stores a deploy hook (`Codebase/Setup/certbot_deploy_hook.sh`) in the lineage's renewal config. The hook reloads the running nginx if its config passes `nginx -t`, so a manual `certbot renew --config-dir Certs/<site> --work-dir Certs/<site>/work --logs-dir Certs/<site>/logs` serves the new certificate too.

**HTTP-01** runs `certbot --webroot` while nginx keeps port 80. Every port-80 server answers `/.well-known/acme-challenge/` from `/var/www/edge-acme` (also on internal sites), so port 80 must be reachable from the internet. A brand-new HTTP-01 site has no nginx server yet, so `run.sh` first installs a port-80-only config for it (the challenge plus the redirect), reloads, and then runs a second pass that asks certbot. Until a certificate arrives, the name has no HTTPS server.

**DNS-01** needs no inbound port: `dns_provider` `cloudflare` or `porkbun`.

## Quick start (container)

The image holds Debian's nginx, the renderer, and certbot for HTTP-01 and Cloudflare DNS-01. **It has no Porkbun plugin** (Debian doesn't package one): a Porkbun DNS-01 site needs the native install, and in the container its certbot call fails and the site is skipped. Your config, certificates and `/etc/nginx` stay on the host and are mounted in (see `compose.yml`).

The container reads `Config/` and `Certs/` from a native checkout on the host at `/root/HL-EdgeGate` (where `./configure.sh` writes them); if yours is elsewhere, set `EDGEGATE_HOST_DIR` in the compose `.env`. The commands below use Docker; with Podman, run `podman build` and `podman compose` instead (rootful, for host networking on 80/443).

```bash
docker build -t localhost/hl-edgegate .
mkdir -p /opt/hl-edgegate && cp compose.yml /opt/hl-edgegate/
echo "IMAGE=localhost/hl-edgegate" > /opt/hl-edgegate/.env
cd /opt/hl-edgegate && docker compose up -d
docker compose exec edgegate edgegate-apply              # = ./run.sh, after a sites.json change
docker compose exec edgegate edgegate-apply --dry-run    # certbot staging
docker compose exec edgegate edgegate-apply --no-reload  # everything but the reload (the entrypoint uses this before nginx starts)
docker compose exec edgegate edgegate-health --serve     # every name answers TLS with a valid cert
```

At start the container renders from `Config/sites.json` with the image's own templates. If the render fails, it serves the last config that passed `nginx -t`. If a new HTTP-01 site is waiting for its first certificate, the entrypoint runs `edgegate-apply` again once nginx is up. Run `edgegate-apply` daily (from a systemd timer or cron) to renew certificates. Once `/opt/hl-edgegate/.env` exists (or `.env` in `EDGEGATE_COMPOSE_DIR`), `./run.sh` on that host hands off to the container, so it never renders with an older checkout's templates.

`ci-image-test.sh` checks a built image end to end with rootless podman. It renders a site and proxies a request through it. It checks the `Server` header and the forwarding headers, re-renders and reloads live, and confirms a broken config is refused. It also runs host, proxy and redirect routes over HTTP and HTTPS through `nginx -t` and real requests, and gets a new HTTP-01 site its first certificate with nginx running.

## Config/sites.json

A list of sites:

```json
[
  {
    "domain": "example.com",
    "enable_ssl": true,
    "cert_plugin": "dns-01",
    "dns_provider": "cloudflare",
    "cert_email": "admin@example.com",
    "routes": [
      {"location": "/", "type": "proxy", "target": "http://192.0.2.10:8080"},
      {"location": "/admin", "type": "proxy", "target": "http://192.0.2.10:9000",
       "internal": true},
      {"location": "/files", "type": "host", "target": "/var/www/files"},
      {"location": "/old-docs", "type": "redirect", "target": "https://docs.example.org"},
      {"location": "/accounts", "type": "proxy", "target": "http://127.0.0.1:8087"}
    ]
  },
  {
    "domain": "git.example.com",
    "internal": true,
    "lan_allow": ["192.168.10.0/24"],
    "vpn_allow": ["10.8.0.0/24"],
    "routes": [{"location": "/", "type": "proxy", "target": "http://192.0.2.20:80"}]
  }
]
```

The addresses and ranges above (`192.0.2.x`, `192.168.10.0/24`, `10.8.0.0/24`) are placeholders: put your own backends, LAN and VPN ranges there.

| Site key | Meaning |
|---|---|
| `domain` | The vhost's name. |
| `routes` | `location`, `type`, `target`, plus the route keys below. The site's template follows its root (`/`) route's type; every route type works in every site. |
| `enable_ssl`, `cert_plugin`, `dns_provider`, `cert_email` | Certificates: `dns-01` (`cloudflare`, `porkbun`) or `http-01`. |
| `use_wildcard`, `dns_credentials` | A wildcard cert; a per-site credentials file. |
| `canonical` | `"apex"`: `www.` redirects to the bare name instead of the other way round. |
| `internal` | Only `lan_allow` and `vpn_allow` reach the whole site. **Absent means `true`**: a public site says `"internal": false`. |
| `lan_allow` | The LAN subnets an internal site or route admits. Default: all private ranges. Narrow it to the subnets you trust: a /16 often holds guest Wi-Fi and phones too. |
| `vpn_allow` | Your VPN subnets, admitted to internal and `vpn_only` routes. Default: none. |
| `vpn_user_range` | A part of the VPN for per-user peers, denied unless a route sets `vpn_users`. |
| `accounts_upstream` | `host:port` of the auth service the sign-in gates ask. Default `127.0.0.1:8087`. |

| Route type | `target` | What it does |
|---|---|---|
| `proxy` (default) | `http://host:port` or `https://...`; a bare `host:port` gets `http://` | Proxies the path to the backend. |
| `host` | an absolute directory, e.g. `/var/www/files` | Serves the directory: `/files/a.txt` is `/var/www/files/a.txt`, and `/files` redirects to `/files/`. |
| `redirect` | an `http(s)://` origin | `301` to the target plus the original path and query: `/old-docs/x?y` goes to `https://docs.example.org/old-docs/x?y`. |

| Route key | Meaning |
|---|---|
| `internal` | This route only: LAN and VPN. |
| `vpn_only` | VPN only (`vpn_allow`, or the route's own `vpn_allow` list). |
| `vpn_users` | Let `vpn_user_range` in here. |
| `auth_min` | `member`, `mgmt`, or `org:<service>`: the sign-in gate. |
| `satisfy_any` | The address allowlist OR the gate, instead of both. |
| `targets` | Several replicas (below). |
| `read_auth` | `{"allow": [...], "basic": "Basic ..."}`: a read-only git credential the edge adds to a clone or fetch from those addresses. A push is passed through exactly as it came. |
| `stream` | `true`: no proxy buffering either way, for long-lived streamed responses (MJPEG cameras, server-sent events). |

### Access keys

A key that restricts access is either enforced or the site is **refused**: `run.sh` prints `[REFUSED] <site>: <why>`, generates no vhost for it, and lists it at the end. It is never served with the key quietly ignored.

| Key | HTTPS site | Plain-HTTP site (`enable_ssl: false`) | `redirect` route |
|---|---|---|---|
| `internal` (site) | enforced | enforced | not applied: a redirect answers everyone |
| `internal`, `vpn_only`, `vpn_users` (route) | enforced | enforced | refused |
| `auth_min`, `satisfy_any` | enforced | **refused**: the sign-in would send the session cookie in clear text | refused |
| `read_auth` | enforced | enforced | refused |
| `canonical` | enforced | enforced | n/a |

Also refused: an unknown route type, a `host` target that isn't an absolute path, a `redirect` target that isn't an `http(s)://` URL, and a domain listed twice.

## Sign-in gates

A route with `auth_min` sends a subrequest to `accounts_upstream` before each request:

```
GET /account/api/verify?min=member              (auth_min: member)
GET /account/api/verify?min=mgmt                (auth_min: mgmt)
GET /account/api/verify?min=member&service=reports  (auth_min: org:reports)
```

Your service answers **2xx** to let the request through, **401** to send the visitor to `https://<site>/accounts?from=<path>` to sign in, or **403** to refuse. **The site must serve that `/accounts` page itself**, usually as a route to your auth service (`{"location": "/accounts", "type": "proxy", "target": "http://127.0.0.1:8087"}`). Otherwise the 401 redirect lands on whatever the site's `/` route answers. Sign-in gates need `enable_ssl: true`. On a 2xx, the edge copies `X-Account-Email`, `-Name`, `-Role`, `-Orgs`, `-Org-Roles` and `-MFA` from the answer to the backend. On an ungated route, the edge clears those headers from the request, so a client can't make them up.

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

## Environment variables and flags

| Variable | Default | Used by | Meaning |
|---|---|---|---|
| `EDGEGATE_NGINX_DIR` | `/etc/nginx` | `run.sh`, the renderer | The nginx tree vhosts and drop-ins are installed into, and where the renderer looks for the conf nginx is serving (HTTP-01). nginx itself still reads its built-in path. Tests point it at a temporary tree. |
| `EDGEGATE_ERROR_DIR` | `/var/www/edge-errors` | the renderer | Where the error pages are copied. The vhosts serve them from `/var/www/edge-errors`, so change it only for tests. |
| `EDGEGATE_ACME_DIR` | `/var/www/edge-acme` | the renderer, certbot | The HTTP-01 webroot certbot writes to and the port-80 servers serve from. |
| `EDGEGATE_RELOAD_CMD` | unset | `ssl_manager.py` | How to reload nginx after certbot gets a certificate. Unset means `nginx -t` plus `systemctl reload nginx`. `""` skips the reload (the image sets this: `edgegate-apply` reloads). Any other value is run as a shell command. |
| `EDGEGATE_COMPOSE_DIR` | `/opt/hl-edgegate` | `run.sh` | Where the container's compose project (`compose.yml` + `.env`) lives. When its `.env` exists, `run.sh` hands off to the container. Unset, `/srv/docker/hl-edgegate` (the location earlier versions of this README gave) is also recognised. |
| `EDGEGATE_FORCE_NATIVE` | `0` | `run.sh` | `1`: render and install from this checkout even on a host where the compose project's `.env` exists (normally `run.sh` hands off to the container there). |
| `EDGEGATE_HOST_DIR` | `/root/HL-EdgeGate` | `compose.yml` | The host folder whose `Config/` and `Certs/` the container mounts. Set it in the compose `.env`. |
| `EDGEGATE_NGINX_PID` | `/run/nginx.pid` | the certbot deploy hook | The pid file of the nginx to reload (tests). |

| Command | Flags |
|---|---|
| `./run.sh` | `--dry-run`: render and run certbot against staging. Nothing is installed. |
| `edgegate-apply` (container) | `--dry-run` as above. `--no-reload`: render, get certs, install and run `nginx -t`, but don't reload (the entrypoint, before nginx runs). |

## Layout

```
Codebase/
  build_nginx.py    sites.json -> GeneratedConfs/*.conf
  route_rules.py    the decisions the templates must not make themselves (gates, pools, read_auth)
  ssl_manager.py    certbot per site, symlinks the certs
  request_log.py    the JSON request log drop-in
  upgrade_map.py    the $connection_upgrade map drop-in (WebSockets)
  Templates/        proxy/host x http/https, the HTTP-01 bootstrap, and the shared _*.j2 parts
                    (_route.j2 renders every route type)
  Static/           the edge's error pages
  Setup/            the example config, DNS plugin installers, the certbot deploy hook,
                    host tuning, logrotate
  Tests/            pytest
docker/             the container's entrypoint, edgegate-apply, edgegate-health
run.sh, setup.sh, configure.sh, status.sh, stop.sh, test.sh
```

`Config/`, `Certs/` and `GeneratedConfs/` are git-ignored.

## Tests

```bash
./test.sh                  # makes .venv with pytest + jinja2, runs the suite
```

The unit tests render the real templates and read the output: allowlists, gate order, every route type, error pages, pools, canonical redirects, the HTTP-01 location, the request log, and certbot commands. The workflow tests (`test_run_sh.py`, `test_workflow_*.py`) run the real `configure.sh` and `run.sh` on a copy of the repo, with fake `nginx`, `systemctl` and `certbot`. Without jinja2 the render tests skip. Without pytest, `ci-test.sh` runs the tests that need only the standard library.

## License

MIT
