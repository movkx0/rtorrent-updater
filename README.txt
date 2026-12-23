rTorrent automatic updates on Debian Forky
=========================================

This updater selects a new binary for an existing rTorrent service.
It expects a working rTorrent and WireGuard setup. The installer does not
create the rtorrent service account, service, configuration, session or VPN.

Before installing on another host
---------------------------------

Check that the host has all of the following.

* Debian's rtorrent package at /usr/bin/rtorrent, systemd, sudo, python3,
  iproute2, curl and ca-certificates. The build also needs space in /opt
  and permission to execute programs there.
* An active /etc/systemd/system/rtorrent.service running as User=rtorrent.
  Its original start command should look like this (one line).

    ExecStart=/usr/bin/rtorrent -n -o import=/home/rtorrent/.rtorrent.rc -o system.daemon.set=true

* An active wg-quick@wg0.service with both IPv4 and IPv6 on wg0.
  rTorrent must listen on TCP 16153 on both VPN addresses and expose
  SCGI with XML-RPC at 127.0.0.1:5000. The updater expects ss -Hlnte
  to identify the listeners by their rtorrent.service cgroup.

From the project directory, run both checks as your regular login user.

    ./rtorrent-update preflight
    ./rtorrent-update check

Preflight checks the local service, its start command, the live client and
library versions, VPN bindings and listeners. It makes no changes and does
not contact GitHub. The second command checks GitHub for the latest stable
release. Neither command compiles software. Resolve failures before installing.
If the paths, VPN or ports differ, adapt the updater to that host first.

Install
-------

Back up your configuration and session data first. From your regular account
run the following command, which can restart rTorrent during installation.

    bash install.sh

Read the package transaction before confirming. The installer installs build
dependencies with APT, creates a non-login rtorrent-build user and installs
the root-owned updater and systemd units. It runs the first update immediately.
Expect a few minutes for compilation. The timer is enabled only if this first
run succeeds. For progress in another terminal

    sudo journalctl -fu rtorrent-update.service

The timer wakes at 05:15 local time each day. The updater contacts GitHub
every third calendar day after a successful check. A missed run is caught
up after boot. Build failures retry on the next daily wake. No update is
activated while rTorrent is deliberately stopped. Start the original
service first if you want an immediate switchover.

Update source and checks
------------------------

https://github.com/rakshasa/rtorrent/releases/latest
Only stable vX.Y.Z releases with both upstream source archives and matching
GitHub SHA-256 digests are accepted. These checks rely on GitHub and the
upstream maintainers, not an independent signature. No arbitrary branch
commits are deployed. A release is built by a separate unprivileged systemd
unit without network access. It uses six compiler jobs and a 12 GiB limit.
It starts a disposable loopback-only daemon with a private RPC socket.
Only the program and the matching libtorrent.so.N go into the version
directory in /opt/rtorrent-auto. Older releases remain available for recovery.

The updater selects a new binary using only this file

    /etc/systemd/system/rtorrent.service.d/90-auto-update.conf

The original service, /usr/bin/rtorrent, .rtorrent.rc and the configured
session directory are retained. The new binary uses -D for legacy port
directives, -n to avoid duplicate imports and the existing daemon options.
The service still runs as rtorrent. There is no change to ruTorrent, Nginx,
WireGuard, UFW or Radarr. The one restart on activation briefly interrupts
transfers. Normal systemd stop timeouts apply if the old daemon hangs.

After a restart, the updater checks the client and library versions, VPN
bindings and TCP listeners twice. Failure triggers an attempt
to restore the previous binary and restart it. This does not revert session
data or fix unrelated service failures. There's no continuous watchdog.
A failed update may be retried the next day. Disable the timer to stop retries.

Operations
----------

    systemctl list-timers --all rtorrent-update.timer
    sudo journalctl -u rtorrent-update.service -n 80 --no-pager
    /usr/local/libexec/rtorrent-update preflight
    /usr/local/libexec/rtorrent-update check
    sudo /usr/local/libexec/rtorrent-update stage
    sudo /usr/local/libexec/rtorrent-update update

Check reports the selected and upstream versions. Stage builds and tests
a release without deploying it. Update runs immediately without waiting for
the three-day interval. The scheduler and manual commands share a lock.

Restore the previous binary and pause automatic changes

    sudo /usr/local/libexec/rtorrent-update rollback

Return specifically to the distro binary and pause automatic changes

    sudo /usr/local/libexec/rtorrent-update debian

Resume after a manual rollback

    sudo /usr/local/libexec/rtorrent-update resume
    sudo systemctl enable --now rtorrent-update.timer

Disable scheduled updates without changing the active version

    sudo systemctl disable --now rtorrent-update.timer

Emergency recovery if the updater is unavailable
-------------------------------------------------

Stop scheduling and wait for any in-progress updater to finish. If the
managed drop-in exists, move only that file outside the drop-in directory.

    sudo systemctl disable --now rtorrent-update.timer
    sudo mv /etc/systemd/system/rtorrent.service.d/90-auto-update.conf /var/backups/rtorrent-update.disabled
    sudo systemctl daemon-reload
    sudo systemctl restart rtorrent
    systemctl status rtorrent --no-pager

This returns control to the original service. Avoid deleting session files.

Offline tests
-------------

Run the compatibility tests from the project directory. They simulate
systemd, network interfaces and SCGI, and leave the live service alone.

    python3 -B -m unittest discover -s tests
