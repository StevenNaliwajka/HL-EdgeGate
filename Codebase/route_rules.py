"""Per-route decisions the vhost template needs, kept OUT of the template.

Stdlib only, and imported by nothing heavier, so a test can call these rules directly
without jinja2 and without standing up a render. A rule expressed only as a `{% if %}`
in a .j2 file can be checked in exactly one way -- render the whole file and read the
output -- which is why this one lived unexamined long enough to send every visitor of a
login-less service to a sign-in page.
"""

import ipaddress
import re

# The two branded 403 pages in Codebase/Static.
SIGNIN_403 = "403.html"           # signing in may genuinely help
ADDRESS_403 = "403-private.html"  # it cannot: the refusal was about WHERE you are


def error_page_403(route):
    """Which 403 page a route should serve.

    There are two unrelated ways to be refused with a 403 here, and only one of them a
    visitor can do anything about:

      * the route's allowlist refused the client's address (public internet, or a plain
        LAN client on a vpn_only route). No account changes that.
      * an auth service role gate (auth_request) answered 403 because the signed-in account
        ranks below the route's auth_min. Signing in as someone else can fix that.

    A route only has the second kind if it declares an auth_min, so that is the test.
    Offering "Sign in" on a route without one is a loop: it lands the visitor back on
    this same page -- for a service with no login at all, forever.
    """
    return SIGNIN_403 if (route or {}).get("auth_min") else ADDRESS_403


def satisfy_mode(route):
    """Whether this route's two gates are an OR rather than an AND.

    A route can carry an ADDRESS gate (`internal` or `vpn_only`, rendered as
    allow/deny) and a ROLE gate (`auth_min`, rendered as an auth_request). nginx
    combines them with AND by default: the client must be at an allowed address AND
    carry a good-enough session. `satisfy any` makes it an OR -- either one admits.

    That is a real audience, not a convenience: "me on the VPN, or a collaborator
    signing in from anywhere" is how a file drop is meant to be reachable, and expressing
    it as an AND would mean every collaborator also needed a VPN peer.

    Returned only when BOTH gates are actually present. `satisfy any` on a route with
    one gate does nothing in nginx, so stamping it there would leave a directive in the
    config implying a second gate that was never configured -- the kind of line someone
    later reads as evidence.
    """
    r = route or {}
    if not r.get("satisfy_any"):
        return None
    if not r.get("auth_min"):
        return None
    if not (r.get("internal") or r.get("vpn_only")):
        return None
    return "any"


# The role rungs that still exist. `colab` is retired (tenancy is by ORG now, see
# auth_gate below); a route that still says it is served the mgmt gate, which is the
# fail-closed reading -- an unmigrated sites.json can only get narrower, never wider.
ROLE_GATES = ("member", "mgmt")
ORG_PREFIX = "org:"
# A service name becomes part of an nginx location name AND of a query string, so it is
# held to a shape that can be neither: lowercase, digits and hyphens, short.
_SERVICE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def org_service(route):
    """The service an `org:<service>` gate names, or None for any other gate."""
    m = (route or {}).get("auth_min") or ""
    if not m.startswith(ORG_PREFIX):
        return None
    svc = m[len(ORG_PREFIX):]
    return svc if _SERVICE.match(svc) else None


def auth_gate(route):
    """The internal location this route's auth_request asks, or None for no gate.

    Two kinds of gate:

      * a ROLE gate (`member`, `mgmt`) -> /_auth_<role>, verify?min=<role>
      * an ORG gate (`org:<service>`)   -> /_auth_org_<service>, which asks the auth
        service whether one of the caller's orgs is entitled to <service>. It answers
        with X-Account-Orgs (those orgs), and the upstream shows their data only.

    Anything else -- the retired `colab`, a malformed service, a typo -- is served the
    mgmt gate. Raising here would drop the whole vhost from the build, which is a far
    bigger outage than one route being too strict; opening it would be the one outcome
    a gate exists to prevent.
    """
    m = (route or {}).get("auth_min")
    if not m:
        return None
    if m in ROLE_GATES:
        return "_auth_" + m
    svc = org_service(route)
    if svc:
        return "_auth_org_" + svc.replace("-", "_")
    return "_auth_mgmt"


def org_gate_services(routes):
    """Every service an org gate on this vhost names, sorted, so the template renders
    exactly one /_auth_org_<service> location per service it actually uses."""
    return sorted({s for s in (org_service(r) for r in routes or []) if s})


_BASIC = re.compile(r"^Basic [A-Za-z0-9+/]+={0,2}$")


def read_auth(route):
    """A route's read-only git credential, checked, or None.

    `read_auth` = {"allow": [addresses or CIDRs], "basic": "Basic <base64 user:token>"}:
    the edge adds that Authorization to a git FETCH (info/refs?service=git-upload-pack,
    POST .../git-upload-pack) of this path from one of `allow` that carries no
    credentials of its own: machines on a trusted network can fetch a private repo
    before they have a git credential of their own (say, to install the tool that
    would give them one). A push, or any other request, passes exactly as it came.

    Anything malformed drops the whole credential: it goes into a header and into a
    map key, so a stray quote or newline must never reach the template.
    """
    ra = (route or {}).get("read_auth")
    if not isinstance(ra, dict):
        return None
    basic = str(ra.get("basic") or "")
    if not _BASIC.match(basic):
        return None
    allow = []
    for a in ra.get("allow") or []:
        try:
            allow.append(str(ipaddress.ip_network(str(a).strip(), strict=False)))
        except ValueError:
            return None
    return {"allow": allow, "basic": basic} if allow else None


# One upstream of a pool: scheme://host[:port], nothing after it. A path would have to be
# the same on every member and nginx's upstream block has no place for one.
_ORIGIN = re.compile(r"^(https?)://(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(:\d{1,5})?/?$")
# Health is judged PER REQUEST, never remembered. A member that refuses, resets or times
# out hands that very request to the next member (the location's proxy_next_upstream),
# and the next request tries it again: max_fails=0 switches off nginx's failure
# accounting. With max_fails=1 fail_timeout=10s a member marked failed stays out for the
# whole window even after it is back, so two members restarted one after the other
# inside 10 s (exactly what a rolling deploy does) leave a worker with "no live
# upstreams", and nginx answers 502 without trying anyone (measured: 11 of 20
# requests during a rolling deploy). Without the accounting a
# request fails only when every member is down at that moment. The price: while one
# member is down, the requests dealt to it spend one refused connect first (under a
# millisecond on a LAN; POOL_CONNECT_TIMEOUT when its host is gone).
POOL_MAX_FAILS = 0
# How long a connect to one member may take before the next is tried. Members are on
# a LAN, where a connect that takes a second is a dead host.
POOL_CONNECT_TIMEOUT = "3s"


def pool_members(route):
    """The upstreams of a route served by SEVERAL replicas, or None for an ordinary one.

    A route names them in `targets` (a list of origins); `target` stays beside it and
    is the first of them, so an edge still running an older template serves the route
    through that one upstream instead of not at all.

    Returns (scheme, ["host:port", ...]) for two or more distinct origins of one scheme.
    Anything else is None and the route is proxied to `target` as before: one target is
    not a pool, and a list nginx cannot express (mixed schemes, a path, a blank) must
    not render a block that fails `nginx -t` and takes every other vhost down with it.
    `pool_problem` says why, for the build log.
    """
    r = route or {}
    if r.get("type", "proxy") != "proxy":
        return None
    targets = r.get("targets")
    if not isinstance(targets, (list, tuple)) or len(targets) < 2:
        return None
    scheme, members = None, []
    for t in targets:
        m = _ORIGIN.match(str(t).strip()) if isinstance(t, str) else None
        if not m:
            return None
        if scheme not in (None, m.group(1)):
            return None
        scheme = m.group(1)
        port = m.group(3) or (":443" if scheme == "https" else ":80")
        member = m.group(2) + port
        if member not in members:
            members.append(member)
    return (scheme, members) if len(members) >= 2 else None


def pool_problem(route):
    """Why a route that lists `targets` is NOT served as a pool, or None when it is (or
    never asked). build_nginx prints it: a pool silently served by one replica looks
    exactly like a working one until that replica stops."""
    r = route or {}
    targets = r.get("targets")
    if targets is None or r.get("type", "proxy") != "proxy":
        return None
    if pool_members(r):
        return None
    if not isinstance(targets, (list, tuple)):
        return "targets is not a list"
    if len(targets) < 2:
        return "targets names fewer than two upstreams"
    return ("targets must be two or more distinct origins of one scheme, "
            "scheme://host[:port] with no path: %r" % (list(targets),))


def stamp_pools(domain, routes):
    """Give every pooled route its upstream block's name and return the blocks.

    Sets route["pool"] (the name, or None; with it the scheme and the connect timeout)
    and returns [{"name", "scheme", "members": ["host:port", ...], "max_fails"}], one per pooled route, in route order. Upstream blocks live at nginx's http level, shared by every vhost, so the
    name carries the domain and the route's place: two sites with a route at the same
    location never collide.
    """
    slug = re.sub(r"[^A-Za-z0-9]", "_", str(domain or "site"))
    pools = []
    for n, route in enumerate(routes or [], 1):
        got = pool_members(route)
        if not got:
            route["pool"] = None
            continue
        name = "edge_pool_%s_%d" % (slug, n)
        route["pool"] = name
        route["pool_scheme"] = got[0]
        route["pool_connect_timeout"] = POOL_CONNECT_TIMEOUT
        pools.append({"name": name, "scheme": got[0], "members": got[1],
                      "max_fails": POOL_MAX_FAILS})
    return pools


def annotate_routes(routes):
    """Stamp each route with the decisions the template must not make for itself.

    Called once, where the site config is read. Doing it here (rather than as a jinja
    global) keeps every existing renderer -- including the tests that build their own
    Environment -- working unchanged, and keeps the rule callable from a plain unit test.
    """
    for route in routes or []:
        route["error_page_403"] = error_page_403(route)
        route["satisfy"] = satisfy_mode(route)
        route["auth_gate"] = auth_gate(route)
        # The service an org gate names; the template renders one /_auth_org_<svc>
        # location per distinct value, so it needs no extra render argument.
        route["org_gate"] = org_service(route)
        route["read_auth"] = read_auth(route)
    return routes


ROUTE_TYPES = ("proxy", "host", "redirect")
# Route keys that restrict who reaches a route. None of them may be silently dropped.
GATE_KEYS = ("internal", "vpn_only", "vpn_users", "auth_min", "satisfy_any", "read_auth")
_HOST_DIR = re.compile(r"^/[^\s;{}'\"\\$]*$")
_REDIRECT_TO = re.compile(r"^https?://[^\s;{}'\"\\$]+$")


def site_problems(site):
    """Why build_nginx must REFUSE this site (no vhost, said out loud), or [] when it can
    be rendered as written.

    Every key that restricts access is either rendered by every template or refused here:
    a gate that is quietly left out serves the route open, which is the one outcome a gate
    exists to prevent. Refused:

      * `auth_min` on a site without `enable_ssl`: the sign-in would run over plain HTTP,
        so the session cookie (and the password on the sign-in page) crosses the network
        in clear text. `internal`, `vpn_only` and `canonical` DO work over HTTP and are
        rendered there.
      * a gate key on a `redirect` route: nginx answers `return` in its rewrite phase,
        BEFORE any allow/deny or auth_request runs, so the gate could never apply.
      * a route type the templates do not know, a `host` target that is not an absolute
        directory path, a `redirect` target that is not an http(s) URL: each would render
        a vhost that fails `nginx -t` or does something else than asked.
    """
    problems = []
    ssl = bool((site or {}).get("enable_ssl"))
    for route in (site or {}).get("routes") or []:
        loc = str(route.get("location", "")).strip() or "(no location)"
        kind = route.get("type", "proxy")
        target = str(route.get("target") or "").strip()
        if kind not in ROUTE_TYPES:
            problems.append("route %s: unknown type %r (proxy, host or redirect)" % (loc, kind))
            continue
        if route.get("auth_min") and not ssl:
            problems.append(
                "route %s: auth_min on a site without enable_ssl -- a sign-in over plain "
                "HTTP sends the session cookie in clear text; set enable_ssl: true" % loc)
        if kind == "redirect":
            gates = [k for k in GATE_KEYS if route.get(k)]
            if gates:
                problems.append(
                    "route %s: %s on a redirect route would never run (nginx answers the "
                    "redirect before any access check); gate the target instead"
                    % (loc, ", ".join(gates)))
            if not _REDIRECT_TO.match(target):
                problems.append("route %s: a redirect target must be an http(s) URL, got %r"
                                % (loc, target))
        if kind == "host" and not _HOST_DIR.match(target):
            problems.append("route %s: a host target must be an absolute directory path, "
                            "got %r" % (loc, target))
    return problems
