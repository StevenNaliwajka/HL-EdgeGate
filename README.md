# HL-EdgeGate

Nginx config generation and Certbot SSL management for the HL ecosystem. Reads site definitions from a single JSON file, renders Nginx configs via Jinja2 templates, and obtains / renews certificates through Certbot (DNS-01 or HTTP-01).

---

## Features

- Single-source-of-truth `Config/sites.json` drives every config
- Host and reverse-proxy route types, HTTP and HTTPS variants
- DNS-01 plugin support for Cloudflare and Porkbun (wildcard certs)
- Idempotent: re-running the pipeline just refreshes what's changed
- Dry-run mode for previewing generated configs before deploying

---

## Quick Start

```bash
./setup.sh               # install Nginx, Certbot, Python venv, DNS plugins
./configure.sh           # initialize Config/ and pick DNS providers
$EDITOR Config/sites.json
./run.sh                 # render configs → obtain certs → deploy → reload
./run.sh --dry-run       # same pipeline, stops before deploy
./test.sh                # run unit tests
```

---

## Architecture

```
Codebase/
├── build_nginx.py      — renders Jinja2 templates into GeneratedConfs/
├── ssl_manager.py      — orchestrates Certbot, symlinks certs, reloads Nginx
├── deploy_configs.py   — copies GeneratedConfs/ to Nginx sites-enabled
├── Setup/              — host install helpers (Nginx, Certbot, DNS plugins)
├── Templates/          — Jinja2 templates: host/proxy × http/https
└── Tests/              — pytest coverage across every module
```

Generated output lives in `GeneratedConfs/` (gitignored). DNS provider credentials live in `Config/cloudflare.ini` and `Config/porkbun.ini` (gitignored).

---

## Conventions

- Site definitions: `Config/sites.json`
- DNS credentials: `Config/{provider}.ini` — never commit
- Do not edit the 9 wrapper scripts — project logic lives in `hooks/`
