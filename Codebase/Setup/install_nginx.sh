#!/bin/bash

echo "Installing Nginx..."

# ── Helpers ──────────────────────────────────────────────────────────

systemd_healthy() {
  # Returns 0 if systemctl can talk to systemd (D-Bus is alive).
  systemctl is-system-running >/dev/null 2>&1
  # is-system-running exits 0/1 for valid states, but returns a bus
  # error (exit 1 + "Transport endpoint" on stderr) when D-Bus is dead.
  # Disambiguate by checking stderr.
  if systemctl is-system-running 2>&1 | grep -qi "transport endpoint"; then
    return 1
  fi
  return 0
}

repair_systemd() {
  # Re-exec systemd to restore the D-Bus connection. This fixes the
  # "Transport endpoint is not connected" error without a reboot.
  echo "systemd D-Bus connection is broken — attempting repair..."
  if sudo systemctl daemon-reexec 2>&1 | grep -qi "transport endpoint"; then
    echo "daemon-reexec also failed. Trying daemon-reload..."
    sudo systemctl daemon-reload 2>/dev/null
  fi

  # Verify the fix took hold
  if ! systemd_healthy; then
    echo "ERROR: systemd is still unreachable after repair attempt."
    echo "A reboot is required:  sudo reboot"
    return 1
  fi

  echo "systemd connection restored."
  return 0
}

# ── Install ──────────────────────────────────────────────────────────

if ! command -v nginx >/dev/null 2>&1; then
  echo "Nginx not found. Installing..."
  sudo apt update

  # apt install can fail if systemd is broken (post-install scripts call
  # systemctl). Capture the exit code and repair if needed.
  if ! sudo apt install -y nginx; then
    if ! systemd_healthy; then
      repair_systemd || exit 1
      # Finish the interrupted dpkg configuration
      echo "Completing interrupted package configuration..."
      sudo dpkg --configure -a
    else
      echo "ERROR: apt install failed for a non-systemd reason."
      exit 1
    fi
  fi

  echo "Nginx installed successfully."
else
  echo "Nginx is already installed."
fi

# ── Ensure systemd is healthy before touching services ───────────────

if ! systemd_healthy; then
  repair_systemd || exit 1
fi

# ── Enable service ───────────────────────────────────────────────────

if ! systemctl is-enabled nginx >/dev/null 2>&1; then
  echo "Enabling Nginx service..."
  sudo systemctl enable nginx
else
  echo "Nginx service is already enabled."
fi

# If another process is listening on port 80 but systemd can't control it
if pgrep -x nginx > /dev/null && ! systemctl is-active --quiet nginx; then
  echo "Nginx process found, but not tracked by systemd. Killing and restarting..."
  sudo killall nginx
fi

# ── Restart ──────────────────────────────────────────────────────────

echo "Restarting Nginx with systemd..."
sudo nginx -t && sudo systemctl restart nginx
