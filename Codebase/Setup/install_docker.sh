#!/bin/bash
# Installs Docker Engine + Compose v2 so the standalone container path
# (Dockerfile / docker-compose.yml) is ready to use. Invoked by hooks/setup.sh.

echo "Installing Docker..."

# Already good? nothing to do.
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "Docker and Compose v2 are already installed."
  docker --version
  docker compose version
else
  # 1. Docker Engine via the distro package.
  if ! command -v docker >/dev/null 2>&1; then
    echo "Docker not found. Installing via apt..."
    sudo apt update
    sudo apt install -y docker.io || true
  fi

  # 2. Compose v2 plugin (package name differs across distro versions).
  if ! docker compose version >/dev/null 2>&1; then
    echo "Installing Docker Compose v2 plugin..."
    sudo apt install -y docker-compose-v2 2>/dev/null \
      || sudo apt install -y docker-compose-plugin 2>/dev/null \
      || true
  fi

  # 3. Fallback: official convenience script (pulls Engine + Compose plugin).
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo "Falling back to the official Docker install script..."
    command -v curl >/dev/null 2>&1 || sudo apt install -y curl
    curl -fsSL https://get.docker.com | sudo sh
  fi
fi

# Enable and start the daemon.
if command -v systemctl >/dev/null 2>&1; then
  sudo systemctl enable --now docker 2>/dev/null || true
fi

# Allow the invoking (non-root) user to run docker without sudo.
TARGET_USER="${SUDO_USER:-$USER}"
if [ -n "$TARGET_USER" ] && ! id -nG "$TARGET_USER" 2>/dev/null | grep -qw docker; then
  echo "Adding '$TARGET_USER' to the 'docker' group..."
  sudo usermod -aG docker "$TARGET_USER" || true
  echo "[!] Log out/in (or run 'newgrp docker') for the group change to take effect."
fi

if command -v docker >/dev/null 2>&1; then
  docker --version
  docker compose version || echo "[!] Docker Compose v2 is still unavailable."
else
  echo "[!] Docker installation did not complete. Install it manually:"
  echo "    https://docs.docker.com/engine/install/"
fi
