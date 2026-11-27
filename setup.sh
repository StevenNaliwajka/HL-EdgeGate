#!/bin/bash
# setup.sh — self-contained install for HL-EdgeGate on a fresh Debian 12 LXC.
# Installs exactly what run.sh needs: nginx, certbot, and a Python venv with jinja2
# for Codebase/build_nginx.py. For the container path see README.md.
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
export DEBIAN_FRONTEND=noninteractive

echo "== HL-EdgeGate setup =="
apt-get update -qq
apt-get install -y -qq nginx python3 python3-venv python3-pip sudo certbot
systemctl enable --now nginx

# Python venv + deps for the config generator (build_nginx.py uses jinja2).
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet jinja2
[ -f requirements.txt ] && pip install --quiet -r requirements.txt || true

# Ensure a site manifest exists so run.sh's builder doesn't crash on a fresh box
# (empty list = no vhosts generated; edit Config/sites.json to add domains).
mkdir -p Config
[ -f Config/sites.json ] || echo '[]' > Config/sites.json

echo "setup complete — edit Config/sites.json, then ./run.sh to deploy nginx vhosts."
