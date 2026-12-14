#!/usr/bin/env bash
# One-time setup of a fresh Lightsail Ubuntu 24.04 server (docs/DEPLOYMENT_LIGHTSAIL.md). Run as the ubuntu user:
#   bash bootstrap.sh
# Installs Docker, adds swap, prepares /opt/flyzenia with env files holding newly generated secrets.
# Safe to run again: existing env files and secrets are never overwritten.
set -euo pipefail

APP_DIR=/opt/flyzenia

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

# 2 GB of swap so image pulls and Next.js start-up never run the box out of memory.
if ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

# Unattended security updates.
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

sudo mkdir -p "$APP_DIR/env"
sudo chown -R "$USER":"$USER" "$APP_DIR"
[ -f "$APP_DIR/env.example" ] || cp "$(dirname "$0")/env.example" "$APP_DIR/" 2>/dev/null \
  || { echo "Copy infra/lightsail/* to $APP_DIR first" >&2; exit 1; }
chmod 700 "$APP_DIR/env"

secret() { openssl rand -base64 "$1" | tr -d '\n'; }

if [ ! -f "$APP_DIR/env/api.env" ]; then
  storefront_secret=$(secret 32)
  awk '/^######## env\/api.env/{on=1;next} /^########/{on=0} on' "$APP_DIR/env.example" > "$APP_DIR/env/api.env"
  awk '/^######## env\/web.env/{on=1;next} /^########/{on=0} on' "$APP_DIR/env.example" > "$APP_DIR/env/web.env"
  awk '/^######## env\/edge.env/{on=1;next} /^########/{on=0} on' "$APP_DIR/env.example" > "$APP_DIR/env/edge.env"
  sed -i "s|^PII_ENCRYPTION_KEY=.*|PII_ENCRYPTION_KEY=$(secret 32)|" "$APP_DIR/env/api.env"
  sed -i "s|^MARKETING_LINK_SECRET=.*|MARKETING_LINK_SECRET=$(secret 32)|" "$APP_DIR/env/api.env"
  sed -i "s|^STOREFRONT_SECRET=.*|STOREFRONT_SECRET=${storefront_secret}|" "$APP_DIR/env/api.env" "$APP_DIR/env/web.env"
  chmod 600 "$APP_DIR"/env/*.env
  echo "Created $APP_DIR/env/{api,web,edge}.env with new secrets."
  echo "Fill every <...> value in them, then copy PII_ENCRYPTION_KEY to your password manager."
else
  echo "$APP_DIR/env already set up; left as it is."
fi

echo "Done. Log out and back in once so the docker group applies."
