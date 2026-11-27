"""Branded gateway error pages: placement + exposure regression guards.

Two things here are load-bearing for security, not cosmetics:

1. `error_page` must stay INSIDE the per-route location blocks. nginx inherits it into
   any location that doesn't define its own, which would include the /_auth_*
   auth_request subrequest locations -- and an Accounts 502/403 rewritten into a 200
   HTML page reads to auth_request as "authorized", failing every role gate OPEN.
2. The server-level LAN+VPN allowlist is guarded by `internal | default(true)`, so
   build_nginx has to pass `internal` explicitly. When it didn't, every vhost got
   `deny all` -- public sites included -- and off-LAN visitors got a 403.
"""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from Codebase.build_nginx import install_error_pages

CODEBASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = CODEBASE_DIR / "Templates"
STATIC_DIR = CODEBASE_DIR / "Static"

GATEWAY_CODES = "error_page 500 502 503 504 /_edge/50x.html;"
# There are TWO 403 pages: a route with a role gate offers a sign-in, a route refused by
# address alone must not (see test_403_page_choice.py). The pair below is what a route
# may legitimately carry; which one it gets is that module's business, not this one's.
FORBIDDEN_PAGES = ("error_page 403 /_edge/403.html;",
                   "error_page 403 /_edge/403-private.html;")


def render(routes=None, **extra):
    """Render proxy_https.conf.j2 the way build_nginx.build_configs does."""
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    ctx = dict(
        domain="example.com",
        all_domains=["example.com", "www.example.com"],
        routes=routes if routes is not None
        else [{"location": "/", "type": "proxy", "target": "http://192.0.2.1:8080"}],
        cert_path="/fake/certs/example.com",
        target=None,
    )
    ctx.update(extra)
    return env.get_template("proxy_https.conf.j2").render(**ctx)


def _server_prelude(rendered):
    """Everything in the main HTTPS server before its first location block."""
    return rendered.split("location =")[0]


# --------------------------------------------------------------------- placement

def test_route_locations_get_both_error_pages():
    rendered = render()
    assert GATEWAY_CODES in rendered
    assert any(page in rendered for page in FORBIDDEN_PAGES)


def test_error_pages_are_not_at_server_level():
    """If these leak to server level they also apply to the /_auth_* locations."""
    prelude = _server_prelude(render())
    assert "error_page" not in prelude


def test_auth_subrequest_locations_carry_no_error_page():
    """A 502 from the Accounts upstream must stay a 502 inside the subrequest, or
    auth_request reads the substituted 200 page as a successful authorization."""
    rendered = render(routes=[{"location": "/", "type": "proxy",
                              "target": "http://192.0.2.1:8080", "auth_min": "org:pcb"}])
    for line in rendered.splitlines():
        if line.strip().startswith("location = /_auth_"):
            assert "error_page" not in line, line


def test_gated_route_keeps_the_signin_redirect():
    """The 401 -> @signin hop must survive alongside the new directives."""
    rendered = render(routes=[{"location": "/", "type": "proxy",
                               "target": "http://192.0.2.1:8080", "auth_min": "member"}])
    assert "error_page 401 = @signin;" in rendered
    assert GATEWAY_CODES in rendered


def test_status_codes_are_preserved():
    """No `=` in these error_page directives: a 502 must reach the client as a 502,
    not as a 200, or /status and every uptime check go blind."""
    for line in render().splitlines():
        stripped = line.strip()
        if stripped.startswith("error_page") and "_edge/" in stripped:
            assert "=" not in stripped, stripped


def test_handler_locations_are_internal_with_a_stock_fallback():
    rendered = render()
    handlers = [l.strip() for l in rendered.splitlines()
                if l.strip().startswith("location = /_edge/")]
    assert len(handlers) == 3, handlers          # 50x, 403, 403-private
    for handler in handlers:
        assert "internal;" in handler, handler
        assert "root /var/www/edge-errors;" in handler, handler
        # missing file must degrade to nginx's stock error, never a bogus 404
        assert "try_files" in handler and "=" in handler, handler
        # without this the vhost's LAN allowlist re-denies the internal redirect and
        # blocks its own 403 page (verified on the dev twin: stock 153-byte body)
        assert "allow all;" in handler, handler


def test_redirect_routes_get_no_error_pages():
    """A `return 301` route never reaches an upstream, so it has nothing to fail."""
    rendered = render(routes=[{"location": "/store", "type": "redirect",
                               "target": "https://www.example.edu"}])
    assert GATEWAY_CODES not in rendered


# ---------------------------------------------------------------------- exposure

def test_public_site_has_no_server_level_denial():
    assert "deny all;" not in _server_prelude(render(internal=False))


def test_internal_site_is_still_denied():
    assert "deny all;" in _server_prelude(render(internal=True))


def test_exposure_defaults_closed_when_the_flag_is_absent():
    """Absent (what a scaffold row renders as) must stay closed."""
    assert "deny all;" in _server_prelude(render())


# ----------------------------------------------------------------------- install

def test_shipped_pages_are_self_contained():
    """No external asset may be referenced: the upstream that would serve it is the
    one that just failed. Pages must also be free of the {{ }} of a template."""
    pages = sorted(STATIC_DIR.glob("*.html"))
    assert {p.name for p in pages} == {"403.html", "403-private.html", "50x.html"}
    for page in pages:
        html = page.read_text()
        for needle in ("<script", "src=", "@import", "<link "):
            assert needle not in html, f"{page.name} references something external: {needle}"
        assert "{{" not in html, f"{page.name} looks like an unrendered template"


def test_install_error_pages_copies_readable_files(tmp_path):
    dest = tmp_path / "edge-errors"
    assert install_error_pages(STATIC_DIR, dest) is True
    for name in ("50x.html", "403.html"):
        installed = dest / name
        assert installed.exists()
        assert installed.stat().st_mode & 0o777 == 0o644
        assert installed.read_text() == (STATIC_DIR / name).read_text()


def test_install_error_pages_warns_instead_of_raising(tmp_path):
    """An uncreatable destination degrades to the stock pages; it must NOT abort the
    build and take every site's config down with it. The blocker is a regular file in
    the parent position (mkdir -> NotADirectoryError) rather than a 0o500 directory,
    because run.sh runs this as root and root ignores directory permissions."""
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    assert install_error_pages(STATIC_DIR, blocker / "edge-errors") is False


def test_install_error_pages_handles_an_empty_source(tmp_path):
    assert install_error_pages(tmp_path / "nothing-here", tmp_path / "dest") is False
