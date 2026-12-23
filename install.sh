#!/bin/bash
# Run with bash install.sh from your normal login account.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ((EUID == 0)); then echo "Run as your normal account, without sudo." >&2; exit 1; fi
if (( $# > 1 )) || [[ $# == 1 && $1 != --check ]]; then
    echo "Usage: bash install.sh [--check]" >&2
    exit 2
fi

# Check both existing applications before installing anything. Pass the local
# script on stdin so www-data doesn't need access to the login user's home.
./rtorrent-update preflight
sudo -v
sudo -u www-data env GIT_CONFIG_GLOBAL=/dev/null GIT_OPTIONAL_LOCKS=0 \
    /usr/bin/python3 -I - --preflight < rutorrent-update
sudo /usr/bin/python3 -I "$PWD/rtorrent-wg" plan
if [[ ${1-} == --check ]]; then
    echo "Local checks finished. No updates or firewall changes applied."
    exit 0
fi

# Avoid upgrading an existing PHP-FPM stack just to get the CLI for linting.
php_packages=()
if [[ ! -x /usr/bin/php ]]; then php_packages=(php-cli); fi
sudo apt-get update
sudo apt-get install --no-install-recommends --no-remove \
  python3 iproute2 git "${php_packages[@]}" g++ make pkg-config libcurl4-openssl-dev libssl-dev libncurses-dev \
  libxmlrpc-core-c3-dev zlib1g-dev libexpat1-dev patchelf curl ca-certificates
if ! getent passwd rtorrent-build >/dev/null; then
    sudo useradd --system --user-group --no-create-home --home-dir /nonexistent \
      --shell /usr/sbin/nologin rtorrent-build
fi
test "$(id -u rtorrent-build)" != 0
test "$(getent passwd rtorrent-build | cut -d: -f7)" = /usr/sbin/nologin
sudo install -d -m 0755 -o root -g root /opt/rtorrent-auto /etc/systemd/system/rtorrent.service.d
sudo install -d -m 0700 -o root -g root /var/lib/rtorrent-update
sudo install -D -m 0755 -o root -g root -t /usr/local/libexec rtorrent-update rutorrent-update rtorrent-wg
sudo -u www-data env GIT_CONFIG_GLOBAL=/dev/null /usr/local/libexec/rutorrent-update --check
backup=$(sudo mktemp -d /var/backups/rutorrent-preupdate.XXXXXXXX)
echo "Saving a private ruTorrent snapshot in $backup"
sudo tar --acls --xattrs -czf "$backup/rutorrent.tar.gz" -C /var/www rutorrent

if [[ -d /etc/nginx ]]; then
    for example in nginx/sites-available/*.example nginx/snippets/rutorrent-web.conf; do
        dest="/etc/$example"
        if [[ -e $dest || -L $dest ]]; then
            echo "Keeping existing $dest"
        else
            sudo install -D -m 0644 -o root -g root "$example" "$dest"
        fi
    done
fi

sudo install -m 0644 -o root -g root rtorrent-wg.service \
    rtorrent-update.{service,timer} rutorrent-update.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/rtorrent-wg.service \
    /etc/systemd/system/{rtorrent,rutorrent}-update.{service,timer}
sudo systemctl enable --now rtorrent-wg.service
sudo systemctl start rtorrent-update.service
sudo systemctl start rutorrent-update.service
sudo systemctl enable --now rtorrent-update.timer rutorrent-update.timer
systemctl list-timers --all rtorrent-update.timer rutorrent-update.timer --no-pager
