#!/bin/bash

# Exit immediately on any error
set -e
# Empty *.conf globs expand to nothing (no sites configured yet) instead of the
# literal pattern, so the deploy/cleanup loops below are skipped cleanly.
shopt -s nullglob

echo "Running Nginx Deployer..."

# CONTAINER HOST (compose project in $EDGEGATE_COMPOSE_DIR, default /opt/hl-edgegate, see
# README.md): nginx and the renderer run in the container, with the templates of the image
# deployed. Rendering here, from this checkout, could install OLDER templates and reload a
# disabled unit -- so hand the same job to the container's run.sh twin. The location the
# README used to give (/srv/docker/hl-edgegate) is still recognised.
COMPOSE_DIR="${EDGEGATE_COMPOSE_DIR:-/opt/hl-edgegate}"
if [ -z "${EDGEGATE_COMPOSE_DIR:-}" ] && [ ! -f "$COMPOSE_DIR/.env" ] && [ -f /srv/docker/hl-edgegate/.env ]; then
  COMPOSE_DIR=/srv/docker/hl-edgegate
fi
if [ -f "$COMPOSE_DIR/.env" ] && [ "${EDGEGATE_FORCE_NATIVE:-0}" != 1 ]; then
  cd "$COMPOSE_DIR"
  exec docker compose exec -T edgegate edgegate-apply "$@"
fi

# Define paths
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
VENV_PATH="$PROJECT_ROOT/.venv"
BUILD_SCRIPT="$PROJECT_ROOT/Codebase/build_nginx.py"
GENERATED_DIR="$PROJECT_ROOT/GeneratedConfs"
NGINX_DIR="${EDGEGATE_NGINX_DIR:-/etc/nginx}"
NGINX_AVAILABLE="$NGINX_DIR/sites-available"
NGINX_ENABLED="$NGINX_DIR/sites-enabled"

# Parse CLI flags
DRY_RUN=false

for arg in "$@"; do
  case "$arg" in
    --dry-run)
      DRY_RUN=true
      ;;
    *)
      echo "Unknown argument: $arg"
      exit 1
      ;;
  esac
done

# Activate Python virtual environment
if [ ! -d "$VENV_PATH" ]; then
  echo "Virtual environment not found at $VENV_PATH. Run ./setup.sh first."
  exit 1
fi

echo "Activating Python virtual environment..."
source "$VENV_PATH/bin/activate"

# Clean and rebuild config files
echo "Cleaning previously generated configs..."
rm -rf "$GENERATED_DIR"
mkdir -p "$GENERATED_DIR"

echo "Generating Nginx configuration files..."
if [ "$DRY_RUN" = true ]; then
  # certbot --dry-run (staging) for every certificate, and nothing installed anywhere
  PYTHONPATH="$PROJECT_ROOT" python "$BUILD_SCRIPT" --dry-run
  echo "Dry run enabled. Skipping deployment."
  echo "Generated configs can be found in: $GENERATED_DIR"
else
  PYTHONPATH="$PROJECT_ROOT" python "$BUILD_SCRIPT"
  echo "Deploying configuration files to Nginx..."

  sudo mkdir -p "$NGINX_AVAILABLE" "$NGINX_ENABLED"

  # What is installed now, so a render that fails `nginx -t` is taken back out rather than
  # left in place for the next nginx restart (or reboot) to fail on.
  BACKUP="$(mktemp -d)"
  trap 'rm -rf "$BACKUP"' EXIT
  mkdir -p "$BACKUP/available" "$BACKUP/enabled"
  for file in "$NGINX_AVAILABLE"/*.conf; do sudo cp -a "$file" "$BACKUP/available/"; done
  for file in "$NGINX_ENABLED"/*.conf; do sudo cp -a "$file" "$BACKUP/enabled/"; done

  echo "Cleaning out old Nginx site configs..."
  for file in "$NGINX_AVAILABLE"/*.conf; do
    filename=$(basename "$file")
    if [ ! -f "$GENERATED_DIR/$filename" ]; then
      echo "Removing stale config: $filename"
      sudo rm -f "$NGINX_AVAILABLE/$filename"
      sudo rm -f "$NGINX_ENABLED/$filename"
    fi
  done

  for file in "$GENERATED_DIR"/*.conf; do
    filename=$(basename "$file")

    echo "Deploying: $filename"

    # Remove existing files if they exist
    sudo rm -f "$NGINX_ENABLED/$filename"
    sudo rm -f "$NGINX_AVAILABLE/$filename"

    # Copy and link new configs
    sudo cp "$file" "$NGINX_AVAILABLE/$filename"
    sudo ln -s "$NGINX_AVAILABLE/$filename" "$NGINX_ENABLED/$filename"
  done

  # BBR + worker_connections: host settings the proxy depends on, re-asserted each
  # deploy so a rebuilt host cannot quietly run on Debian's defaults.
  sudo "$PROJECT_ROOT/Codebase/Setup/host_tuning.sh"

  echo "Testing Nginx configuration..."
  if sudo nginx -t; then
    echo "Reloading Nginx..."
    sudo systemctl reload nginx
    echo "Deployment completed successfully."
    # HTTP-01 for a site nginx did not answer the challenge for until this reload (a new
    # site): build_nginx installed the challenge location and left the certificate for
    # now. Ask for it once, with that location live.
    if [ -s "$GENERATED_DIR/.acme-pending" ] && [ "${EDGEGATE_ACME_PASS:-0}" != 1 ]; then
      echo "HTTP-01: nginx now answers the challenge for: $(tr '\n' ' ' < "$GENERATED_DIR/.acme-pending")"
      echo "Running a second pass to request the certificates..."
      rm -rf "$BACKUP"
      EDGEGATE_ACME_PASS=1 exec bash "${BASH_SOURCE[0]}" "$@"
    fi
  else
    echo "Nginx configuration test failed. Aborting reload."
    sudo rm -f "$NGINX_AVAILABLE"/*.conf "$NGINX_ENABLED"/*.conf
    for file in "$BACKUP/available"/*.conf; do sudo cp -a "$file" "$NGINX_AVAILABLE/"; done
    for file in "$BACKUP/enabled"/*.conf; do sudo cp -a "$file" "$NGINX_ENABLED/"; done
    echo "Restored the configs that were installed before this run."
    exit 1
  fi
fi
