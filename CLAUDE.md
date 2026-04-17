# HL-EdgeGate

Nginx config generation and SSL certificate management via Certbot with DNS-01 plugin support (Cloudflare, Porkbun).

## Quick Reference

- Build: `./build.sh`
- Test: `./test.sh`
- Run: `./run.sh` (deploy configs + reload Nginx)
- Configure: `./configure.sh`

## Architecture

Python application that reads site definitions from `Config/sites.json`, generates Nginx configs via Jinja2 templates, and manages SSL certificates through Certbot. Supports host and proxy route types with HTTP/HTTPS variants. Templates live in `Codebase/Templates/`.

## Codebase Layout

```
Codebase/
├── build_nginx.py         — Reads sites.json, generates Nginx configs via Jinja2
├── ssl_manager.py         — Certbot orchestration (DNS-01/HTTP-01, cert symlinks, reload)
├── deploy_configs.py      — Copies generated configs to Nginx sites-enabled
├── Setup/
│   ├── install_nginx.sh        — Nginx package installation
│   ├── install_python.sh       — Python + pip setup
│   ├── install_certbot.sh      — Certbot installation
│   ├── select_dns_plugins.sh   — Interactive DNS plugin picker
│   ├── setup_venv.sh           — Virtual environment creation
│   ├── create_config.sh        — Config directory initialization
│   └── plugins/                — Per-provider certbot plugin installers
├── Templates/             — Jinja2 Nginx config templates (host/proxy × http/https)
└── Tests/                 — 11 pytest test files covering all modules
```

## Conventions

- Site definitions: `Config/sites.json`
- Generated configs: `GeneratedConfs/{domain}.conf`
- DNS credentials: `Config/cloudflare.ini`, `Config/porkbun.ini`
- Dry-run mode: `./run.sh --dry-run`

## Do Not

- Do not edit the 8 wrapper scripts
- Do not put source code outside `Codebase/`
- Do not commit `Config/` (contains DNS credentials)
- Do not commit `GeneratedConfs/` (generated output)
