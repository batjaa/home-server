#!/bin/bash
# Install Google Chrome inside the Webtop container if it is not already present.
# Runs as root via linuxserver custom-cont-init.d on container start.
set -euo pipefail

if command -v google-chrome-stable >/dev/null 2>&1 || command -v google-chrome >/dev/null 2>&1; then
  echo "[custom-init] Google Chrome already installed, skipping"
  exit 0
fi

echo "[custom-init] Installing google-chrome-stable"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends wget gnupg ca-certificates

install -d -m 0755 /usr/share/keyrings
wget -qO- https://dl.google.com/linux/linux_signing_key.pub \
  | gpg --dearmor -o /usr/share/keyrings/google-linux.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-linux.gpg] http://dl.google.com/linux/chrome/deb/ stable main" \
  > /etc/apt/sources.list.d/google-chrome.list

apt-get update
apt-get install -y --no-install-recommends google-chrome-stable
apt-get clean
rm -rf /var/lib/apt/lists/*
