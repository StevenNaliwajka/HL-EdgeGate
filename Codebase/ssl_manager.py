import subprocess
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR.parent / "Config"

RENEW_DAYS = 30

# HTTP-01 runs certbot --webroot: certbot writes the challenge token here and the nginx
# that holds port 80 serves it (every port-80 server renders Templates/_acme.j2 with this
# root). certbot --standalone would need port 80 to itself, i.e. nginx stopped.
ACME_WEBROOT = Path(os.environ.get("EDGEGATE_ACME_DIR") or "/var/www/edge-acme")
# certbot keeps --deploy-hook in each lineage's renewal conf, so a renewal by a plain
# `certbot renew --config-dir ...` reloads nginx too, not only one made by a deploy.
DEPLOY_HOOK = BASE_DIR / "Setup" / "certbot_deploy_hook.sh"


def lineage_name(site) -> str:
    """The certbot lineage every deploy must write: live/<this>/ is what nginx and the
    symlink step read. Without --cert-name certbot picks a lineage by EXACT name set, so
    when the www. twin was dropped from subdomains, `-d git.x` no longer
    matched the old [git.x, www.git.x] lineage: certbot issued into git.x-0001 and the
    served lineage was never renewed again. Certificates ran to 20 days left that way."""
    return (site.get("all_domains") or [site["domain"]])[0]


def expires_within(chain: Path, days: int) -> bool:
    """True if the certificate at `chain` expires within `days`, or cannot be read.
    Unreadable answers True on purpose: the cost of a needless certbot call is a few
    seconds, the cost of a skipped renewal is an expired certificate."""
    try:
        r = subprocess.run(["openssl", "x509", "-checkend", str(int(days) * 86400),
                            "-noout", "-in", str(chain)],
                           capture_output=True, timeout=20)
    except Exception:
        return True
    return r.returncode != 0


def get_certificate_if_needed(site, cert_path: Path, test_mode=False):
    domain = site["domain"]
    # default to single if not provided
    all_domains = site.get("all_domains", [domain])
    email = site.get("cert_email")
    plugin = site.get("cert_plugin")
    dns_provider = site.get("dns_provider")
    wildcard = site.get("use_wildcard", False)

    if cert_path.exists() and not test_mode:
        # certbot run with --config-dir <cert_path> writes the lineage to
        # live/<first -d name>/, which is where build_nginx and the symlink step look.
        # This used to test live/fullchain.pem, a path certbot never writes, so every
        # deploy re-ran certbot for every site. THAT CALL IS THE ONLY RENEWAL THIS
        # EDGE HAS: the lineages live under a per-site --config-dir, which the system
        # `certbot renew` timer never reads. So an existing cert skips certbot only while
        # it has more than RENEW_DAYS left; inside that window certbot runs and renews.
        lineage = all_domains[0] if all_domains else domain
        for live_path in (cert_path / "live" / lineage, cert_path / "live"):
            chain = live_path / "fullchain.pem"
            if chain.exists() and (live_path / "privkey.pem").exists():
                if not expires_within(chain, RENEW_DAYS):
                    print(f"Certificate already exists for {domain}")
                    return
                print(f"[renew] {domain} expires within {RENEW_DAYS} days; running certbot")
                break
        else:
            print(f"[!] Cert path exists but cert files are missing. Reissuing for {domain}...")

    if plugin == "dns-01":
        if not email:
            raise ValueError(f"Missing cert_email for domain '{domain}' using DNS-01 plugin.")
        success = run_certbot_dns01(site, email, dns_provider, cert_path, wildcard, test_mode)
    elif plugin == "http-01":
        success = run_certbot_http01(site, email, cert_path, test_mode)
    else:
        print(f"[!] Unknown cert plugin '{plugin}' for {domain}")
        return

    if success and not test_mode:
        symlink_cert_to_letsencrypt(domain, cert_path, all_domains)
        reload_nginx()

def run_certbot_dns01(site, email, provider, cert_path, wildcard=False, test_mode=False):
    domain = site["domain"]
    all_domains = site.get("all_domains", [domain])

    creds_map = {
        "cloudflare": ("--dns-cloudflare", CONFIG_DIR / "cloudflare.ini"),
        "porkbun": ("--dns-porkbun", CONFIG_DIR / "porkbun.ini"),
    }

    if provider not in creds_map:
        print(f"Unsupported DNS provider for dns-01: {provider}")
        return False

    plugin_flag, creds_file = creds_map[provider]
    # A per-site credentials file (`dns_credentials`, e.g. a second Cloudflare
    # account's token) so a site can be certed via a DIFFERENT account.
    _override = (site.get('dns_credentials') or '').strip()
    if _override:
        creds_file = CONFIG_DIR / _override

    domains = []
    for d in dict.fromkeys(all_domains):   # dedup: apex==www twin collapses to one -d
        domains.extend(["-d", d])
    if wildcard:
        domains.extend(["-d", f"*.{domain.lstrip('*.')}"])

    cmd = [
        "certbot", "certonly",
        plugin_flag,
        f"--dns-{provider}-credentials", str(creds_file),
        f"--dns-{provider}-propagation-seconds=30",
        "--non-interactive",
        "--agree-tos",
        "--preferred-challenges", "dns",
        "--email", email,
        *domains,
        "--config-dir", str(cert_path),
        "--cert-name", lineage_name(site),
        "--work-dir", str(cert_path / "work"),
        "--logs-dir", str(cert_path / "logs"),
        "--deploy-hook", str(DEPLOY_HOOK),
    ]

    if test_mode:
        cmd.insert(1, "--dry-run")

    print(f"Requesting DNS-01 cert for {', '.join(all_domains)} ({'wildcard' if wildcard else 'standard'})")
    return subprocess.run(cmd).returncode == 0


def run_certbot_http01(site, email, cert_path, test_mode=False):
    domain = site["domain"]
    all_domains = site.get("all_domains", [domain])

    # --webroot, not --standalone: nginx keeps port 80 and serves the token certbot
    # writes under ACME_WEBROOT (build_nginx makes sure the running nginx has the
    # challenge location for these names before it calls this).
    cmd = [
        "certbot", "certonly",
        "--webroot", "--webroot-path", str(ACME_WEBROOT),
        "--non-interactive",
        "--agree-tos",
        "--preferred-challenges", "http",
        "--email", email,
    ]
    for d in dict.fromkeys(all_domains):   # dedup: a subdomain's two names are one -d
        cmd.extend(["-d", d])
    cmd.extend([
        "--config-dir", str(cert_path),
        "--cert-name", lineage_name(site),
        "--work-dir", str(cert_path / "work"),
        "--logs-dir", str(cert_path / "logs"),
        "--deploy-hook", str(DEPLOY_HOOK),
    ])

    if test_mode:
        cmd.insert(1, "--dry-run")

    print(f"Requesting HTTP-01 cert for {', '.join(all_domains)}")
    return subprocess.run(cmd).returncode == 0

def symlink_cert_to_letsencrypt(domain: str, cert_path: Path, all_domains=None):
    target_domain = all_domains[0] if all_domains else domain
    letsencrypt_live = Path(f"/etc/letsencrypt/live/{target_domain}")
    source_live = cert_path / "live" / domain
    fullchain = source_live / "fullchain.pem"
    privkey = source_live / "privkey.pem"

    if not fullchain.exists() or not privkey.exists():
        print(f"[!] Missing expected cert files in {source_live}")
        return

    try:
        letsencrypt_live.mkdir(parents=True, exist_ok=True)

        for file_name in ["fullchain.pem", "privkey.pem"]:
            src = source_live / file_name
            dest = letsencrypt_live / file_name
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            os.symlink(src, dest)

        print(f"[+] Symlinked certs for {', '.join(all_domains) if all_domains else domain} → /etc/letsencrypt/live/{target_domain}")
    except PermissionError:
        print(f"[!] Permission denied: could not symlink to /etc/letsencrypt/live/{target_domain}")


def reload_nginx():
    # Allow the deployment environment to override how Nginx is reloaded.
    #   unset  -> host behavior: `nginx -t` + `systemctl reload nginx` (default)
    #   ""     -> skip the in-process reload (Docker: a separate container runs
    #             Nginx and the reload is orchestrated by docker-run.sh)
    #   <cmd>  -> run the given shell command to reload (e.g. a docker exec)
    reload_cmd = os.environ.get("EDGEGATE_RELOAD_CMD")
    if reload_cmd is not None:
        if not reload_cmd.strip():
            print("Skipping in-process Nginx reload (handled externally).")
            return
        print(f"Reloading Nginx via: {reload_cmd}")
        try:
            subprocess.run(reload_cmd, shell=True, check=True)
            print("Nginx reloaded successfully.")
        except subprocess.CalledProcessError as e:
            print(f"Failed to reload Nginx: {e}")
        return

    print("Reloading Nginx...")
    try:
        subprocess.run(["nginx", "-t"], check=True)
        subprocess.run(["systemctl", "reload", "nginx"], check=True)
        print("Nginx reloaded successfully.")
    except subprocess.CalledProcessError as e:
        print(f"Failed to reload Nginx: {e}")
