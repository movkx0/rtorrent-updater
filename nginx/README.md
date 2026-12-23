# Serving ruTorrent with Nginx

The combined installer copies these examples if Nginx is installed. It leaves
existing sites, credentials and the running server alone. Enable a single
example only after checking for conflicts with your existing site.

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
