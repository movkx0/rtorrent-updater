#!/bin/bash
# Run with bash install.sh from your normal login account.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ((EUID == 0)); then echo "Run as your normal account, without sudo." >&2; exit 1; fi
usage() {
    echo "Usage: bash install.sh [--check] [--user ACCOUNT] [--public-url URL]" >&2
    exit 2
}
check_only=false
daemon_user=
public_url=
while (( $# )); do
    case $1 in
        --check) check_only=true ;;
        --user)
            [[ -n ${2-} && -z $daemon_user ]] || usage
            daemon_user=$2
            shift ;;
        --public-url)
            [[ -n ${2-} && $2 != -* && -z $public_url ]] || usage
            public_url=$2
            shift ;;
        *) usage ;;
    esac
    shift
done

# Check both existing applications before installing anything. Pass the local
# script on stdin so www-data doesn't need access to the login user's home.
./rtorrent-update preflight
if [[ -z $daemon_user ]]; then
    current_user=$(systemctl show rtorrent.service -p User --value)
    if ! $check_only; then
        printf 'Which account should run the rTorrent daemon? [%s] ' "$current_user" >&2
        if ! IFS= read -r daemon_user; then
            echo "No answer received. Use --user ACCOUNT for unattended selection." >&2
            exit 1
        fi
        if [[ -z $public_url ]]; then
            printf 'Public ruTorrent URL including any proxy path [Enter to keep existing settings] ' >&2
            IFS= read -r public_url || public_url=
        fi
    fi
    daemon_user=${daemon_user:-$current_user}
fi

# Keep credentials and query tokens out of sudo's command log.
if [[ $public_url =~ ^[^/]*//[^/]*@ || $public_url == *'?'* || $public_url == *'#'* ]]; then
    echo "Use a public URL without credentials, query or fragment." >&2
    exit 1
fi

configure_proxy() {
    sudo -u www-data /usr/bin/php -- "$1" "$public_url" /var/www/rutorrent/conf \
        < nginx/configure-rutorrent.php
}

sudo -v
sudo /usr/bin/python3 -I "$PWD/rtorrent-update" check-user "$daemon_user"
sudo -u www-data env GIT_CONFIG_GLOBAL=/dev/null GIT_OPTIONAL_LOCKS=0 \
    /usr/bin/python3 -I - --preflight < rutorrent-update
sudo /usr/bin/python3 -I "$PWD/rtorrent-wg" plan
if [[ -n $public_url ]]; then
    if [[ -x /usr/bin/php ]]; then
        configure_proxy plan
    elif $check_only; then
        echo "Install php-cli to preview the ruTorrent proxy settings." >&2
        exit 1
    fi
fi
if $check_only; then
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
if [[ -n $public_url ]]; then
    configure_proxy apply
fi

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
sudo /usr/local/libexec/rtorrent-update set-user "$daemon_user"
sudo systemctl start rtorrent-update.service
sudo systemctl start rutorrent-update.service
sudo systemctl enable --now rtorrent-update.timer rutorrent-update.timer
systemctl list-timers --all rtorrent-update.timer rutorrent-update.timer --no-pager
