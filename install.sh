#!/bin/bash
# Run with bash install.sh from your normal login account.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ((EUID == 0)); then echo "Run as your normal account, without sudo." >&2; exit 1; fi
test -x /usr/bin/rtorrent
test -f /etc/systemd/system/rtorrent.service
test "$(systemctl show rtorrent.service -p User --value)" = rtorrent
sudo -v
sudo apt-get update
sudo apt-get install --no-install-recommends --no-remove \
  python3 iproute2 g++ make pkg-config libcurl4-openssl-dev libssl-dev libncurses-dev \
  libxmlrpc-core-c3-dev zlib1g-dev libexpat1-dev patchelf curl ca-certificates
if ! getent passwd rtorrent-build >/dev/null; then
    sudo useradd --system --user-group --no-create-home --home-dir /nonexistent \
      --shell /usr/sbin/nologin rtorrent-build
fi
test "$(id -u rtorrent-build)" != 0
test "$(getent passwd rtorrent-build | cut -d: -f7)" = /usr/sbin/nologin
sudo install -d -m 0755 -o root -g root /opt/rtorrent-auto /etc/systemd/system/rtorrent.service.d
sudo install -d -m 0700 -o root -g root /var/lib/rtorrent-update
sudo install -D -m 0755 -o root -g root rtorrent-update /usr/local/libexec/rtorrent-update
sudo install -m 0644 -o root -g root rtorrent-update.service rtorrent-update.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/rtorrent-update.{service,timer}
sudo systemctl start rtorrent-update.service
sudo systemctl enable --now rtorrent-update.timer
systemctl list-timers --all rtorrent-update.timer --no-pager
