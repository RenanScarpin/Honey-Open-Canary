#!/usr/bin/env bash
# Obtain Let's Encrypt certificates for TARGET_HOST.
# Run once before (or just after) starting the stack for the first time.
#
# Usage:  TARGET_HOST=canary.example.com:18443 CERTBOT_EMAIL=you@example.com ./scripts/init-letsencrypt.sh
# Public port 80 must route this hostname's ACME challenge to the fork's HTTP proxy.
set -euo pipefail

: "${TARGET_HOST:?Set TARGET_HOST to your public hostname}"
: "${CERTBOT_EMAIL:?Set CERTBOT_EMAIL to your email address}"

CERT_DIR="./letsencrypt"
CERT_DOMAIN=${TARGET_HOST%%:*}

echo "[init] Starting nginx in the background for ACME challenge…"
docker compose up -d nginx

echo "[init] Requesting certificate for ${CERT_DOMAIN}…"
docker compose run --rm --no-deps --entrypoint certbot certbot certonly \
    --webroot \
    --webroot-path /var/www/certbot \
    --email "${CERTBOT_EMAIL}" \
    --agree-tos \
    --non-interactive \
    -d "${CERT_DOMAIN}"

echo "[init] Certificate obtained. Restarting nginx…"
docker compose restart nginx

echo "[init] Done. Certificates are at ${CERT_DIR}/live/${CERT_DOMAIN}/"
echo "       The certbot service renews them every 12 hours."
