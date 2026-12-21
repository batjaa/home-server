#!/bin/bash
# Install Google Chrome (if needed) and wrap every launcher so it works
# inside the unprivileged Webtop container.
# Runs as root via linuxserver custom-cont-init.d on every container start.
set -euo pipefail

CHROME_BIN="/opt/google/chrome/google-chrome"
WRAPPER="/usr/local/bin/wrapped-google-chrome"
DESKTOP_USER="${CUSTOM_USER:-abc}"
# linuxserver keeps the Unix account as abc (PUID); CUSTOM_USER is the display name.
if ! getent passwd "$DESKTOP_USER" >/dev/null 2>&1; then
  DESKTOP_USER="abc"
fi
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"
DESKTOP_HOME="${DESKTOP_HOME:-/config}"

install_chrome_if_needed() {
  if [ -x "$CHROME_BIN" ] || command -v google-chrome-stable >/dev/null 2>&1 || command -v google-chrome >/dev/null 2>&1; then
    echo "[custom-init] Google Chrome already installed"
    return 0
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
}

write_desktop_file() {
  local dest="$1" mode="${2:-0644}"
  cat > "$dest" << 'EOF'
[Desktop Entry]
Version=1.0
Name=Google Chrome
Comment=Access the Internet
Exec=/usr/local/bin/wrapped-google-chrome %U
Terminal=false
X-MultipleArgs=false
Type=Application
Icon=google-chrome
Categories=Network;WebBrowser;
MimeType=application/pdf;application/xhtml+xml;application/xml;image/gif;image/jpeg;image/png;image/webp;text/html;text/xml;x-scheme-handler/http;x-scheme-handler/https;
StartupNotify=true
StartupWMClass=google-chrome
Actions=new-window;new-private-window;

[Desktop Action new-window]
Name=New Window
Exec=/usr/local/bin/wrapped-google-chrome

[Desktop Action new-private-window]
Name=New Incognito Window
Exec=/usr/local/bin/wrapped-google-chrome --incognito
EOF
  chmod "$mode" "$dest"
}

# Keep the Chrome profile in a non-default directory so remote debugging works.
# Moves an existing default profile once; never overwrites an existing one.
setup_cdp_profile_dir() {
  local cfg="${DESKTOP_HOME}/.config"
  local default_dir="${cfg}/google-chrome"
  local profile_dir="${cfg}/google-chrome-profile"

  install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" -m 0700 "$cfg"

  if [ -L "$default_dir" ]; then
    return 0
  fi
  if [ -d "$default_dir" ]; then
    if [ -e "$profile_dir" ]; then
      echo "[custom-init] google-chrome and google-chrome-profile both exist; leaving Chrome profile layout unchanged"
      return 0
    fi
    if pgrep -f '/opt/google/chrome/chrome' >/dev/null 2>&1; then
      echo "[custom-init] Chrome is running; moving its profile on next container start"
      return 0
    fi
    mv "$default_dir" "$profile_dir"
  elif [ ! -e "$profile_dir" ]; then
    install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" -m 0700 "$profile_dir"
  fi
  ln -s google-chrome-profile "$default_dir"
  chown -h "$DESKTOP_USER:$DESKTOP_USER" "$default_dir"
  echo "[custom-init] Chrome profile at ${profile_dir} (default path symlinked)"
}

install_wrapper_and_launchers() {
  if [ ! -x "$CHROME_BIN" ]; then
    echo "[custom-init] Chrome binary missing, skipping wrapper"
    return 0
  fi

  # Same approach as linuxserver's /usr/local/bin/wrapped-chromium:
  # --no-sandbox --test-type unless the container is already unconfined (Seccomp 0).
  cat > "$WRAPPER" << 'EOF'
#! /bin/bash
BIN=/opt/google/chrome/google-chrome

# Only clear stale locks when Chrome is not already running.
if ! pgrep -f '/opt/google/chrome/chrome' >/dev/null 2>&1; then
  rm -f "${HOME}/.config/google-chrome-profile/Singleton"*
fi

# Remote debugging for listing automation, reachable on 127.0.0.1 inside this
# container only. Chrome 136+ ignores --remote-debugging-port on the default
# data directory (it resolves symlinks), so the profile lives in the
# non-default google-chrome-profile directory; ~/.config/google-chrome is a
# symlink to it.
CDP_ARGS=()
if [ -d "${HOME}/.config/google-chrome-profile" ]; then
  CDP_ARGS=(--user-data-dir="${HOME}/.config/google-chrome-profile" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222)
fi

if grep -q 'Seccomp:[[:space:]]*0' /proc/1/status; then
  exec "$BIN" --password-store=basic "${CDP_ARGS[@]}" "$@"
else
  exec "$BIN" --password-store=basic --no-sandbox --test-type "${CDP_ARGS[@]}" "$@"
fi
EOF
  chmod 0755 "$WRAPPER"
  ln -sfn "$WRAPPER" /usr/local/bin/google-chrome
  ln -sfn "$WRAPPER" /usr/local/bin/google-chrome-stable

  # Intercept the usual /usr/bin names. The real binary stays at $CHROME_BIN.
  if [ -L /usr/bin/google-chrome-stable ] || [ -e /usr/bin/google-chrome-stable ]; then
    ln -sfn "$WRAPPER" /usr/bin/google-chrome-stable
  fi

  for desktop in /usr/share/applications/google-chrome.desktop /usr/share/applications/com.google.Chrome.desktop; do
    if [ -f "$desktop" ]; then
      sed -i 's|^Exec=/usr/bin/google-chrome-stable|Exec=/usr/local/bin/wrapped-google-chrome|' "$desktop"
    fi
  done

  install -d -m 0755 /usr/local/share/applications
  write_desktop_file /usr/local/share/applications/google-chrome.desktop 0644

  install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" -m 0755 "${DESKTOP_HOME}/.local/share/applications"
  write_desktop_file "${DESKTOP_HOME}/.local/share/applications/google-chrome.desktop" 0755
  chown "$DESKTOP_USER:$DESKTOP_USER" "${DESKTOP_HOME}/.local/share/applications/google-chrome.desktop"

  install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" -m 0755 "${DESKTOP_HOME}/Desktop"
  write_desktop_file "${DESKTOP_HOME}/Desktop/google-chrome.desktop" 0755
  chown "$DESKTOP_USER:$DESKTOP_USER" "${DESKTOP_HOME}/Desktop/google-chrome.desktop"

  # Panel launcher (plugin-15). Safe to write files; the running session may
  # only pick this up after a later panel/session start.
  local panel_dir="${DESKTOP_HOME}/.config/xfce4/panel/launcher-15"
  local panel_xml="${DESKTOP_HOME}/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml"
  install -d -o "$DESKTOP_USER" -g "$DESKTOP_USER" -m 0755 "$panel_dir"
  write_desktop_file "${panel_dir}/google-chrome.desktop" 0755
  chown -R "$DESKTOP_USER:$DESKTOP_USER" "$panel_dir"

  if [ -f "$panel_xml" ] && ! grep -q 'plugin-15' "$panel_xml"; then
    python3 - "$panel_xml" << 'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
text = p.read_text()
old = '''        <value type="int" value="1"/>
        <value type="int" value="2"/>'''
new = '''        <value type="int" value="1"/>
        <value type="int" value="15"/>
        <value type="int" value="2"/>'''
if old not in text:
    sys.exit(0)
text = text.replace(old, new, 1)
oldp = '    <property name="plugin-1" type="string" value="applicationsmenu"/>'
newp = '''    <property name="plugin-1" type="string" value="applicationsmenu"/>
    <property name="plugin-15" type="string" value="launcher">
      <property name="items" type="array">
        <value type="string" value="google-chrome.desktop"/>
      </property>
    </property>'''
if oldp in text:
    text = text.replace(oldp, newp, 1)
    p.write_text(text)
PY
    chown "$DESKTOP_USER:$DESKTOP_USER" "$panel_xml"
  fi

  echo "[custom-init] Chrome wrapper and launchers installed"
}

install_chrome_if_needed
setup_cdp_profile_dir
install_wrapper_and_launchers
