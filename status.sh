#!/usr/bin/env bash
# status.sh: is nginx up, does its config test clean, and which vhosts are live.
cd "$(dirname "$0")" || exit 1
if systemctl is-active --quiet nginx 2>/dev/null; then echo "nginx: running"; else echo "nginx: NOT running"; fi
sudo nginx -t 2>&1 | tail -n 1
n=$(find /etc/nginx/sites-enabled -name '*.conf' 2>/dev/null | wc -l)
echo "vhosts enabled: $n"
[ -f Config/sites.json ] && python3 -c 'import json; print("sites in Config/sites.json: %d" % len(json.load(open("Config/sites.json"))))'
exit 0
