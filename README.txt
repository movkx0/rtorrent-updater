rTorrent and ruTorrent automatic updates on Debian Forky
=======================================================

One installer maintains an existing rTorrent daemon and ruTorrent WebUI.
It sets up independent systemd timers, incoming UFW rules for wg0 and
optional Nginx examples. Set up both applications and the VPN first.

Before installing on another host
---------------------------------

Check that the host has all of the following.

* Debian's rtorrent package at /usr/bin/rtorrent, systemd, sudo, python3,
  git, iproute2, curl and ca-certificates. The build also needs space in /opt
  and permission to execute programs there.
* An active /etc/systemd/system/rtorrent.service running under a non-root
  account. Its start command must import .rtorrent.rc from that account's
  home directory. For example, for the account rtorrent with home
  /home/rtorrent the original command looks like this (one line).

    ExecStart=/usr/bin/rtorrent -n -o import=/home/rtorrent/.rtorrent.rc -o system.daemon.set=true

* An active wg-quick@wg0.service with both IPv4 and IPv6 on wg0.
  rTorrent must listen on TCP 16153 on both VPN addresses and expose
  SCGI with XML-RPC at 127.0.0.1:5000. The updater expects ss -Hlnte
  to identify the listeners by their rtorrent.service cgroup.
* An active UFW firewall with IPV6=yes in /etc/default/ufw. The VPN provider
  should forward TCP and UDP 16153 to this machine.
* A writable Git checkout at /var/www/rutorrent owned by www-data, on
  branch master with origin https://github.com/Novik/ruTorrent.git.
  ruTorrent tracks upstream commits, including unreleased changes. Check
  free space in /var/backups for a complete copy including share/ and .git.

From the project directory, run these commands as your regular login user.

    bash install.sh --check
    ./rtorrent-update check

The installer check uses sudo to check the current daemon account's access
to .rtorrent.rc, inspect the checkout as www-data and read the local
WireGuard and firewall configuration. It checks live rTorrent
versions, VPN addresses and TCP listeners and prints any planned UFW additions.
It does not fetch updates or change the host. The second command queries
GitHub for the latest stable rTorrent release. Resolve errors before installing.

Install
-------

Back up your configuration and session data first. From your regular account
run the following command, which can restart rTorrent during installation.

    bash install.sh

The installer asks which account should run the rTorrent daemon. Press
Enter to keep the current service account, or type an existing non-root
username. For example, to check and then select the account seedbox
without the account prompt, run

    bash install.sh --check --user seedbox
    bash install.sh --user seedbox

Prepare the new account's .rtorrent.rc in its home directory first. Make
sure the account can access the configured session and download directories
and uses the same VPN bindings, peer port and SCGI settings. The installer
checks readability as that account. It leaves files and ownership in place.
It does not create a daemon account or move data. The build account stays
rtorrent-build and the ruTorrent updater still runs as www-data.

Changing accounts restarts the daemon under the new account and its primary
group. If the restart, identity check or live checks fail, the updater tries
to restore the previous account and binary. Keeping the current account
causes no extra restart.

The next prompt asks for the public ruTorrent URL. Enter the full browser URL,
including any port or path prefix, to configure ruTorrent for Nginx. Press
Enter to leave the web settings alone. With --user or --check, supply
--public-url explicitly to include this step. Preview it before installing.

    bash install.sh --check --public-url https://web.example.org/torrents/
    bash install.sh --user seedbox --public-url https://web.example.org/torrents/

The preview needs PHP CLI. Use an HTTP or HTTPS URL without login details,
query parameters or a fragment. This step configures ruTorrent only. Set
up the corresponding Nginx site, TLS and authentication separately.

Review the APT transaction. The installer adds build dependencies, installs
php-cli if /usr/bin/php is missing, creates a non-login rtorrent-build user
and installs root-owned programs and units. It fetches and checks ruTorrent,
then makes a private snapshot in /var/backups/rutorrent-preupdate.XXXXXXXX/.
Protect these backups. They include credentials, settings and profile data.

The installer applies the wg0 rules, starts the two update services and
enables both timers after both services succeed. Allow several minutes for
compilation. Follow progress in a second terminal.

    sudo journalctl -f -u rtorrent-wg -u rtorrent-update -u rutorrent-update

The ruTorrent timer wakes at 04:30 and the rTorrent timer at 05:15 local time.
Each contacts GitHub every third calendar day after a successful check.
Missed runs are caught up after boot. Failures retry at the next daily wake.
The rTorrent updater will not activate a build while the daemon is stopped.

WireGuard, UFW and provider forwarding
--------------------------------------

The installer enables rtorrent-wg.service for wg-quick@wg0.service. It runs
immediately and after each systemd start of that tunnel. Use systemd to start
wg0. Running wg-quick up directly bypasses the service. The helper checks
UFW and adds missing inbound rules for TCP and UDP 16153 on wg0 for both
IPv4 and IPv6. The rules persist and match only traffic arriving on wg0.
Existing matching rules are kept. Review any reported DENY, REJECT or LIMIT
conflict before retrying. The helper never enables UFW, changes its default
policy, opens a web port, restarts WireGuard or edits wg0.conf.

The helper reads [Interface] PreUp and PostUp hooks without executing or
printing them. It reports common UFW and port mapping commands mentioning
16153. A provider-side mapping normally has no local hook. WireGuard's
ListenPort is for the tunnel itself. Check both protocol mappings with your
provider and test from outside the VPN to verify end-to-end reachability.
The local check cannot establish that the provider forwards packets or
that a client is listening on UDP.

    sudo /usr/local/libexec/rtorrent-wg check
    sudo ufw status verbose
    sudo journalctl -u rtorrent-wg.service -n 40 --no-pager

To reapply missing rules while wg0 is up, start rtorrent-wg.service.
Disabling that unit stops future repairs. To remove rules, inspect
sudo ufw status numbered and delete only entries labelled rtorrent-updater,
rechecking numbers after each deletion.

ruTorrent proxy settings and Nginx examples
------------------------------------------

After the private backup, the optional URL step runs as www-data and updates
/var/www/rutorrent/conf/config.local.php. It sets the public base for feed
links, enables CSRF checks, adds the public hostname to the existing allowed
origins and selects SCGI on 127.0.0.1:5000. The upstream conf/config.php
must load config.local.php and remains untouched by the installer.

Keep personal settings outside the lines marked BEGIN and END rtorrent-updater
nginx. Reinstalling with a different URL replaces only that block. To undo
the overrides, remove the marked block or recover the previous local file
from the private snapshot. See nginx/README.md for details.

On a host with /etc/nginx, the installer copies missing files from
nginx/sites-available/ and nginx/snippets/ into matching directories under
/etc/nginx. It leaves existing files and enabled sites alone. Choose
rutorrent-https.example for TLS or rutorrent-loopback.example for local
access on port 8080. See nginx/README.md for setup and testing.

ruTorrent updates and recovery
------------------------------

The ruTorrent service runs as www-data, requires a fast-forward and checks
changed PHP files with /usr/bin/php. Match the CLI version to PHP-FPM.
It refuses staged changes, overlapping edits and changes to profile data.
Keep settings in conf/config.local.php or plugins/<name>/conf.local.php
where supported. The --check command fetches Git objects and leaves deployed
files unchanged. Starting the service respects its three-day schedule.

    systemctl list-timers --all rutorrent-update.timer
    sudo journalctl -u rutorrent-update.service -n 40 --no-pager
    sudo -u www-data env GIT_CONFIG_GLOBAL=/dev/null /usr/local/libexec/rutorrent-update --check
    sudo -u www-data git -C /var/www/rutorrent -c core.fileMode=false status --short
    sudo systemctl start rutorrent-update.service

The web checkout updates in place without automatic rollback. On regression,
pause the timer and compare against the pre-merge reference, created on an
update attempt. Preserve current share/ data and local edits before restoring
individual files from the private snapshot.

    sudo systemctl disable --now rutorrent-update.timer
    sudo -u www-data git -C /var/www/rutorrent diff --stat refs/rutorrent-update/previous HEAD

rTorrent update source and checks
---------------------------------

https://github.com/rakshasa/rtorrent/releases/latest
Only stable vX.Y.Z releases with both upstream source archives and matching
GitHub SHA-256 digests are accepted. These checks rely on GitHub and the
upstream maintainers, not an independent signature. No arbitrary branch
commits are deployed. A release is built by a separate unprivileged systemd
unit without network access. It uses six compiler jobs and a 12 GiB limit.
It starts a disposable loopback-only daemon with a private RPC socket.
Only the program and the matching libtorrent.so.N go into the version
directory in /opt/rtorrent-auto. Older releases remain available for recovery.

The updater records binary and account overrides in this systemd drop-in

    /etc/systemd/system/rtorrent.service.d/90-auto-update.conf

The original service and /usr/bin/rtorrent are retained. The selected
account persists across upgrades, rollbacks and switches to the Debian
binary. The new binary uses -D for legacy port
directives, -n to avoid duplicate imports and the existing daemon options.
One restart on activation briefly interrupts
transfers. Normal systemd stop timeouts apply if the old daemon hangs.

After a restart, the updater checks the client and library versions, VPN
bindings and TCP listeners twice. Failure triggers an attempt
to restore the previous binary and restart it. This does not revert session
data or fix unrelated service failures. There's no continuous watchdog.
A failed update may be retried the next day. Disable the timer to stop retries.

rTorrent operations
-------------------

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

This restores the original service's account, configuration path and binary.
Avoid deleting session files.

Offline tests
-------------

From a normal login account with Python 3, Git and PHP CLI, run the tests
below. They use temporary Git checkouts and PHP configuration files and
simulate privileged commands, systemd, network interfaces, UFW and SCGI.

    python3 -B -m unittest discover -s tests
