import json
import os
import shutil
import argparse
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from Codebase.ssl_manager import get_certificate_if_needed
from Codebase.route_rules import annotate_routes, pool_problem, stamp_pools
from Codebase import request_log

# Template map: (type, ssl) -> template filename
template_map = {
    ("host", False): "host_http.conf.j2",
    ("host", True):  "host_https.conf.j2",
    ("proxy", False): "proxy_http.conf.j2",
    ("proxy", True):  "proxy_https.conf.j2",
}

def template_for(routes, ssl_enabled):
    """(template_name, route_type) for a site. `template_name` is None when nothing
    matches, which means NO VHOST -- see the caller.

    The choice is SITE-level, so it is made by the site's ROOT route and not by
    whichever extra path-prefix happens to be listed first. `redirect` is a per-route
    type handled INSIDE the proxy template's route loop and owns no template, so a
    redirect sub-route sorted first used to match nothing here and skip the ENTIRE
    site. run.sh then removed the previously-working conf as stale, nginx was left with
    no server block for the name, and TLS failed at SNI with "unrecognized name" -- in a
    browser, simply "the site cannot be loaded". One sub-route's type silently deleted a
    whole site while the deploy exited 0 saying "Deployment completed successfully".

    This is a FUNCTION rather than three lines inline because the tests used to carry
    their own copy of `routes[0]["type"]`, which meant the suite re-implemented the bug
    instead of catching it. Anything that wants to know the rule must call this.
    """
    root_route = next(
        (r for r in routes if str(r.get("location", "")).strip() == "/"), None)
    route_type = (root_route or (routes[0] if routes else {})).get("type", "proxy")
    return template_map.get((route_type, ssl_enabled)), route_type


# Where the branded gateway error pages (Codebase/Static/*.html) get installed; the
# vhost templates' error_page locations point their `root` here. They can't be served
# out of the repo itself, which lives under /root (mode 0700) and so is unreadable to
# the nginx worker. EDGEGATE_ERROR_DIR overrides it (Docker path, tests).
ERROR_PAGE_DIR = Path(os.environ.get("EDGEGATE_ERROR_DIR") or "/var/www/edge-errors")


def install_error_pages(static_dir, dest=None):
    """Copy the self-contained error pages somewhere the nginx worker can read them.

    Best-effort on purpose: a failure warns and returns False instead of raising. The
    vhost template pairs every error_page with a `try_files ... =CODE` fallback, so a
    page that never arrived degrades to nginx's stock error rather than a misleading
    404 -- and one unwritable directory must not stop the reload for every other site.
    """
    static_dir = Path(static_dir)
    dest = ERROR_PAGE_DIR if dest is None else Path(dest)
    pages = sorted(static_dir.glob("*.html"))
    if not pages:
        print(f"[warn] no error pages in {static_dir}; vhosts keep nginx's stock ones")
        return False
    try:
        dest.mkdir(parents=True, exist_ok=True)
        os.chmod(dest, 0o755)
        for page in pages:
            target = dest / page.name
            shutil.copyfile(page, target)
            os.chmod(target, 0o644)
    except OSError as e:
        print(f"[warn] could not install error pages to {dest}: {e}; "
              "vhosts keep nginx's stock ones")
        return False
    print(f"Installed error pages -> {dest}: " + ", ".join(p.name for p in pages))
    return True


def normalize_domains(domain: str):
    """Returns (bare_domain, www_domain)."""
    if domain.startswith("www."):
        bare = domain[4:]
        return bare, domain
    # Apex/registrable domains (exactly two labels, e.g. example.com) get a real
    # www. twin to canonicalize to. A subdomain (git.example.com, book.example.com,
    # ...) must NOT gain a "www." prefix: there is no www.<sub> DNS record or cert,
    # and forcing it 301s users to a dead host (e.g. GitLab's external_url is
    # https://git.example.com). Returning the same value twice makes the vhost
    # template skip its bare->www redirect block (guarded by [0] != [1]).
    elif domain.count(".") == 1:
        return domain, f"www.{domain}"
    else:
        return domain, domain

def canonical_name(site, all_domains):
    """The name a site is served at: www. for an apex domain (the default), or the apex itself
    when the site says `"canonical": "apex"`. A site whose apps or payment webhooks POST to
    the bare name needs that: a 301 to www. turns a POST into a GET in most clients, so
    those requests would fail through this edge."""
    if (site.get("canonical") or "").strip().lower() == "apex":
        return all_domains[0]
    return all_domains[1]


def build_configs(test_mode=False):
    BASE_DIR = Path(__file__).resolve().parent
    CONFIG_FILE = BASE_DIR.parent / "Config/sites.json"
    TEMPLATE_DIR = BASE_DIR / "Templates"
    OUTPUT_DIR = BASE_DIR.parent / "GeneratedConfs"
    CERTS_DIR = BASE_DIR.parent / "Certs"
    STATIC_DIR = BASE_DIR / "Static"

    # The edge's error pages and the structured request log's http-level drop-in
    # (Codebase/request_log.py). Not on a dry run, which installs nothing.
    if not test_mode:
        install_error_pages(STATIC_DIR)
        request_log.install()

    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))

    with open(CONFIG_FILE) as f:
        sites = json.load(f)

    # Sites that produced no vhost. Printed as a block at the end because a single line
    # in the middle of a 70-line deploy log is exactly what got missed: the run reports
    # success, and the only other evidence is a `Removing stale config` line further
    # down that reads like routine cleanup.
    skipped = []

    for site in sites:
        domain = site["domain"]
        bare_domain, www_domain = normalize_domains(domain)
        all_domains = [bare_domain, www_domain]
        ssl_enabled = site.get("enable_ssl", False)
        # Decisions the template must not make for itself (which 403 page this route
        # serves): one implementation, in Codebase/route_rules.py, unit-testable.
        routes = annotate_routes(site.get("routes", []))

        cert_path = None
        if ssl_enabled:
            # store certs under bare domain
            cert_path = CERTS_DIR / bare_domain
            # pass www. and bare domains to cert manager
            site["all_domains"] = all_domains
            # Resilience: a failed cert must not break the whole reload. If the
            # certificate can't be obtained, skip this site's vhost entirely so
            # `nginx -t` still passes for every other (successfully-certed) domain.
            try:
                get_certificate_if_needed(site, cert_path, test_mode=test_mode)
            except Exception as e:
                print(f"[skip] cert error for {domain}: {e}")
                continue
            if not (cert_path / "live" / bare_domain / "fullchain.pem").exists():
                print(f"[skip] no cert for {domain}; vhost not generated")
                continue

        # Normalize route targets
        for route in routes:
            if route["type"] == "proxy" and not route["target"].startswith(("http://", "https://")):
                print(f"Auto-prepending 'http://' to target for {domain}")
                route["target"] = f"http://{route['target']}"
            if route["type"] == "proxy" and isinstance(route.get("targets"), list):
                route["targets"] = [
                    t if not isinstance(t, str) or t.startswith(("http://", "https://"))
                    else f"http://{t}" for t in route["targets"]]

        # Load appropriate template once.
        #
        # The template is a SITE-level choice, so it comes from the site's ROOT route --
        # NOT from whichever extra path-prefix happens to be listed first. `redirect` is
        # a per-route type handled INSIDE the proxy template's route loop and has no
        # template of its own, so a redirect sub-route sorted first used to match nothing
        # in template_map, `continue` past the ENTIRE site, and leave no vhost at all.
        # run.sh's deploy step then removed the previously-working conf as stale, nginx
        # was left with no server block for the name, and TLS failed at SNI with
        # "unrecognized name" -- which a browser reports as simply "cannot be loaded".
        # One sub-route's type silently deleted a whole site, and the deploy still exited
        # 0 saying "Deployment completed successfully".
        template_name, route_type = template_for(routes, ssl_enabled)
        if not template_name:
            # Loud, and counted below: this is a CONFIG error, not the transient cert
            # failure the skip above is designed to absorb, and its blast radius is the
            # whole vhost.
            print(f"[SKIP-NO-TEMPLATE] {domain}: root route type {route_type!r} with "
                  f"ssl={ssl_enabled} matches no template. NO VHOST WILL BE GENERATED "
                  f"and any existing one will be removed as stale.")
            skipped.append(domain)
            continue

        template = env.get_template(template_name)

        # Routes served by several replicas (`targets`): one upstream block each, named
        # here so the template only prints them. A list that cannot be a pool is said
        # out loud and served through `target` alone.
        for route in routes:
            why = pool_problem(route)
            if why:
                print(f"[POOL-IGNORED] {domain}{route.get('location', '')}: {why}. "
                      f"Served by {route.get('target')} ALONE.")
        pools = stamp_pools(domain, routes)

        # Render entire config with all routes
        rendered = template.render(
            domain=domain,
            all_domains=all_domains,
            routes=routes,
            pools=pools,
            cert_path=cert_path,
            # Exposure is declared per site in sites.json and MUST be passed
            # explicitly. The template guards its server-level LAN+VPN allowlist with
            # `internal | default(true)`, so omitting this stamped `deny all` on EVERY
            # vhost -- including the ones marked public (internal:false) -- and 403'd
            # every visitor arriving from an off-LAN address. Traffic that reaches us
            # from inside the LAN (the Cloudflare tunnel connector) still matched the
            # allowlist, which is why it hid. An absent flag still means closed.
            internal=site.get("internal", True),
            # The auth service the sign-in gates ask (host:port). Absent -> the
            # template's default, 127.0.0.1:8087.
            accounts_upstream=site.get("accounts_upstream") or None,
            # Who an internal site or route admits: LAN subnets (default: the private
            # ranges), VPN subnets, and the per-user VPN peers kept out unless a route
            # sets vpn_users. Absent -> the template's defaults.
            lan_allow=site.get("lan_allow") or None,
            vpn_allow=site.get("vpn_allow") or None,
            vpn_user_range=site.get("vpn_user_range") or None,
            # The name the site is served at; the other one redirects to it.
            canonical=canonical_name(site, all_domains),
            target=None
        )

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        output_file = OUTPUT_DIR / f"{domain}.conf"
        with open(output_file, "w") as f:
            f.write("# Managed by NginxDeployer\n")
            f.write(rendered)

        print(f"Generated config for {domain} → {output_file}")

    if skipped:
        print("\n!! %d site(s) generated NO vhost and will be dropped from nginx: %s"
              % (len(skipped), ", ".join(skipped)))
        print("!! Those hostnames will fail at TLS SNI ('unrecognized name'), which "
              "looks like the site is down rather than misconfigured.")
    return skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build Nginx configs from sites.json")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run in dry-run mode (test SSL cert requests only)"
    )
    args = parser.parse_args()
    build_configs(test_mode=args.dry_run)
