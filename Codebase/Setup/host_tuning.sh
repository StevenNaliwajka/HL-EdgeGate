#!/usr/bin/env bash
# host_tuning.sh -- the host settings this proxy depends on, owned here so a rebuilt
# host gets them and a deploy re-asserts them. Idempotent; run.sh calls it.
#
#   * BBR congestion control (+ fq, which paces it). The stock cubic halves its window
#     on every loss and, on a lossy client link (Wi-Fi, a busy last mile), collapses to
#     cwnd 1 and backs off for seconds -- measured on a busy edge as 22% of one
#     connection's bytes retransmitted and another at backoff 8 (RTO 59 s). BBR paces
#     to the measured bottleneck and does not treat random loss as congestion.
#   * nginx worker_connections 4096 (stock Debian is 768) with a matching fd limit. A
#     proxy spends two connections per client, so 768 is ~380 concurrent visitors.
#
# ROOT= prefixes every path (tests run against a temp tree); SKIP_APPLY=1 writes files
# without touching the live kernel or nginx.
set -euo pipefail
ROOT="${ROOT:-}"
SYSCTL="$ROOT/etc/sysctl.d/90-edgegate-net.conf"
MODLOAD="$ROOT/etc/modules-load.d/edgegate-bbr.conf"
NGINX_CONF="$ROOT/etc/nginx/nginx.conf"
CONNS=4096
NOFILE=8192

mkdir -p "$(dirname "$SYSCTL")" "$(dirname "$MODLOAD")"
cat > "$SYSCTL" <<'EOF'
# Managed by HL-EdgeGate Codebase/Setup/host_tuning.sh -- do not hand-edit.
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
EOF
echo tcp_bbr > "$MODLOAD"

# The request log's own logrotate stanza (Codebase/request_log.py explains why it is not
# covered by the stock nginx one). Native path only: on a container guest the image
# rotates it itself (docker/entrypoint.sh).
if [ -d "$ROOT/etc/logrotate.d" ]; then
  install -m 0644 "$(dirname "${BASH_SOURCE[0]}")/edge_requests.logrotate" \
    "$ROOT/etc/logrotate.d/edgegate-requests"
fi

if [ -f "$NGINX_CONF" ]; then
  sed -i -E "s/^([[:space:]]*worker_connections)[[:space:]]+[0-9]+;/\1 $CONNS;/" "$NGINX_CONF"
  if grep -qE '^[[:space:]]*worker_rlimit_nofile' "$NGINX_CONF"; then
    sed -i -E "s/^([[:space:]]*worker_rlimit_nofile)[[:space:]]+[0-9]+;/\1 $NOFILE;/" "$NGINX_CONF"
  else
    sed -i -E "0,/^worker_processes[^;]*;/s//&\nworker_rlimit_nofile $NOFILE;/" "$NGINX_CONF"
  fi
fi

if [ "${SKIP_APPLY:-0}" != 1 ]; then
  modprobe tcp_bbr
  sysctl -q -p "$SYSCTL"
  # default_qdisc only applies to qdiscs created from now on; give the live NIC fq so
  # the pacing BBR relies on is in effect without waiting for a reboot.
  dev=$(ip -o route show default | awk '{print $5; exit}')
  [ -n "$dev" ] && tc qdisc replace dev "$dev" root fq || true
  echo "host tuning: cc=$(sysctl -n net.ipv4.tcp_congestion_control)" \
       "worker_connections=$CONNS"
fi
