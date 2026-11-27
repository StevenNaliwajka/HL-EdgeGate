#!/usr/bin/env bash
# configure.sh: make Config/ (an example sites.json on first run), pick the DNS-01
# plugins you need, then offer to edit sites.json.
set -euo pipefail
cd "$(dirname "$0")"
[ -f Config/sites.json ] || bash Codebase/Setup/create_config.sh
if [ -t 0 ]; then
  bash Codebase/Setup/select_dns_plugins.sh
  read -r -p "Edit Config/sites.json now? (y/n) " -n 1 reply; echo
  [[ $reply =~ ^[Yy]$ ]] && "${EDITOR:-nano}" Config/sites.json
fi
echo "Next: ./run.sh --dry-run to preview, then ./run.sh to deploy."
