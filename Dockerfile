# HL-EdgeGate (the reverse proxy in front of every public site) as a container.
# Build it in CI and deploy it by digest; compose.yml runs it.
#
# ONE image: Debian's own nginx 1.22 (the same package and module layout the native guests
# run, so the guest's /etc/nginx tree -- nginx.conf with its host tuning, any conf.d
# drop-ins, the rendered sites -- mounts in and means the same thing), plus the
# renderer that writes those sites: Codebase/ (build_nginx.py + the Jinja templates + the
# error pages) with jinja2 and certbot: HTTP-01 (webroot) and Cloudflare DNS-01. Debian has
# no Porkbun plugin package, so a Porkbun DNS-01 site needs the native install (README).
# The app lives at /root/HL-EdgeGate like the native checkout, because the rendered vhosts
# name certificates by that absolute path (/root/HL-EdgeGate/Certs/<site>/live/...).
# docker/entrypoint.sh renders + installs + `nginx -t`, then runs nginx in the foreground;
# docker/edgegate-apply is the in-container run.sh (docker exec <container> edgegate-apply).
# Base pinned BY DIGEST; the Debian packages come from bookworm at build time.
FROM docker.io/library/debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc
ARG BUILD_SHA=unknown
RUN apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      nginx libnginx-mod-stream logrotate certbot python3-certbot-dns-cloudflare python3-jinja2 openssl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/nginx/sites-enabled/default \
 && printf '%s\n' "${BUILD_SHA}" > /etc/edgegate-build
WORKDIR /root/HL-EdgeGate
COPY Codebase/ /root/HL-EdgeGate/Codebase/
COPY docker/edgegate-apply /usr/local/bin/edgegate-apply
COPY docker/entrypoint.sh /usr/local/bin/edgegate-entrypoint
COPY docker/health.py /usr/local/bin/edgegate-health
RUN chmod 0755 /usr/local/bin/edgegate-apply /usr/local/bin/edgegate-entrypoint /usr/local/bin/edgegate-health \
 && rm -rf /root/HL-EdgeGate/Codebase/Tests \
 && mkdir -p /root/HL-EdgeGate/Config /root/HL-EdgeGate/Certs /root/HL-EdgeGate/GeneratedConfs /var/www/edge-errors /var/www/edge-acme
# The reload is edgegate-apply's (nginx -t, then nginx -s reload in THIS container), not
# ssl_manager's systemctl one.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/root/HL-EdgeGate EDGEGATE_RELOAD_CMD=""
STOPSIGNAL SIGQUIT
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 CMD ["/usr/local/bin/edgegate-health"]
ENTRYPOINT ["/usr/local/bin/edgegate-entrypoint"]
