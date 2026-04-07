#!/bin/bash
# ─────────────────────────────────────────────────────────────────────
# hooks/configure.sh — EdgeGate (Nginx Deployer) configuration.
# ─────────────────────────────────────────────────────────────────────

echo "  EdgeGate Configuration"
echo ""

CONFIG_FILE="$PROJECT_DIR/Config/sites.json"
if [ -f "$CONFIG_FILE" ]; then
    echo "  Sites config: $CONFIG_FILE"
    if [ -t 0 ]; then
        read -p "  Edit sites.json? (y/n) " -n 1 -r
        echo
        [[ $REPLY =~ ^[Yy]$ ]] && ${EDITOR:-nano} "$CONFIG_FILE"
    fi
else
    echo "  ! Config/sites.json not found — run setup.sh first"
fi
