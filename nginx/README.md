# Serving ruTorrent with Nginx

The combined installer copies these examples if Nginx is installed. It leaves
existing sites, credentials and the running server alone. Enable a single
example only after checking for conflicts with your existing site.

## Configure ruTorrent

During interactive installation, enter the public URL after choosing the
daemon account. Press Enter to skip the web configuration. For a preview
and an installation with explicit options, run these from the project root

```sh
bash install.sh --check --public-url https://web.example.org:8443/torrents/
bash install.sh --user rtorrent --public-url https://web.example.org:8443/torrents/
```

Use the URL that appears in the browser. The examples below serve the
site at `/`. If you use a prefix such as `/torrents/`, the front-end proxy
must already route that prefix to ruTorrent. The installer leaves routing,
DNS, certificates and passwords to the administrator.

After the backup, the installer writes a marked block in
`/var/www/rutorrent/conf/config.local.php` as `www-data`. The example above
sets the following values.

| ruTorrent option | Effect |
| --- | --- |
| `$publicURL` | Uses `https://web.example.org:8443/torrents/` for public feed links. A nonempty `RU_PUBLIC_URL` environment variable takes precedence. |
| `$enableCSRFCheck` | Enables browser origin and referrer checks. |
| `$enabledOrigins[]` | Adds `web.example.org` without its scheme, port or path, preserving other allowed hosts. |
| `$scgi_host`, `$scgi_port` | Connects PHP to the local rTorrent daemon at `127.0.0.1:5000`. |

The installer checks PHP syntax without executing the site's configuration.
It preserves other local code. The marked settings take precedence over
earlier assignments to the same variables. An existing local file must be
owned and writable by `www-data`. Symlinks and incomplete markers stop the
step. New files get mode `0600`. Keep the PHP-FPM pool running as `www-data`.

If you already have a site, compare it with the shared snippet. The examples
use a same-origin referrer policy and discard client-supplied forwarded
host and scheme values before passing requests to PHP. Keep the ruTorrent
`httprpc` plugin enabled with these examples. Direct access to `/RPC2`
and `rpc2.php` is blocked.

## Enable an example site

1. In `/etc/nginx/snippets/rutorrent-web.conf`, check the web root and
   `fastcgi_pass` against your PHP-FPM socket in `/run/php/`. Both examples
   require HTTP Basic authentication. The snippet blocks direct web access to
   profiles, configuration, hidden files and the raw RPC endpoint.
2. Point `auth_basic_user_file` at an existing password file outside the web
   root, or create one with `htpasswd` from `apache2-utils`. Use a username
   matching your ruTorrent profile. The following commands are for a **new**
   file. Omit `-c` when adding a user to an existing file.

   ```sh
   sudo htpasswd -cB /etc/nginx/rutorrent.htpasswd torrentuser
   sudo chown root:www-data /etc/nginx/rutorrent.htpasswd
   sudo chmod 0640 /etc/nginx/rutorrent.htpasswd
   ```

3. Pick a site in `/etc/nginx/sites-available/`.
   * `rutorrent-loopback.example` listens only on localhost. For remote
     access, use `ssh -L 8080:127.0.0.1:8080 user@server` and open
     `http://127.0.0.1:8080/` on the client.
   * `rutorrent-https.example` redirects HTTP to HTTPS. Replace
     `rutorrent.example.org` throughout and set your certificate and key paths.
     Keep SCGI on loopback. The installer does not open ports 80 or 443.
4. Enable the chosen site. For example, to enable the loopback site, run

   ```sh
   sudo ln -s /etc/nginx/sites-available/rutorrent-loopback.example /etc/nginx/sites-enabled/rutorrent
   sudo nginx -t && sudo systemctl reload nginx
   ```

If the configuration test fails, fix the reported error or remove the new
symlink before reloading. Keep password files, keys and real site settings
outside the repository.
