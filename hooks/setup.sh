#!/bin/bash
# ─────────────────────────────────────────────────────────────────────
# hooks/setup.sh — EdgeGate (Nginx Deployer) setup.
# ─────────────────────────────────────────────────────────────────────

echo "  EdgeGate (Nginx Deployer) Setup"

# Setup Configs
[ -f "$PROJECT_DIR/Codebase/Setup/create_config.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/create_config.sh"

# Make directories
mkdir -p "$PROJECT_DIR/Certs" "$PROJECT_DIR/Logs" "$PROJECT_DIR/Utils"

# Install Python
[ -f "$PROJECT_DIR/Codebase/Setup/install_python.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/install_python.sh"

# Create VENV and install requirements
[ -f "$PROJECT_DIR/Codebase/Setup/setup_venv.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/setup_venv.sh"

# Install certbot
[ -f "$PROJECT_DIR/Codebase/Setup/install_certbot.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/install_certbot.sh"

# Install Nginx
[ -f "$PROJECT_DIR/Codebase/Setup/install_nginx.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/install_nginx.sh"

# Install Opt Dependencies
[ -f "$PROJECT_DIR/Codebase/Setup/select_dns_plugins.sh" ] && bash "$PROJECT_DIR/Codebase/Setup/select_dns_plugins.sh"

echo "  Setup complete"
echo "  ! Update Config/sites.json, then deploy with ./run.sh"
