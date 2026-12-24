# Sea One deployment

This directory versions the production deployment files used at `/home/ubuntu/market-labs` on Sea One. The public hostname is `https://marketlabs.web.id`, protected by Cloudflare Access. The origin is reachable through Tailscale at `http://100.117.130.117:3080`.

The deployment timer checks `main` in idx-scraper and idx-web every two minutes. Changes to `dev` are ignored. A successful build must pass health and smoke checks before the deployed image revisions are saved. A failed release restores the previous image revisions.

Deployment configuration files in this directory are maintained separately from application releases. The current auto-deploy script reads its configuration from the VPS directory. Committing changes here records them in Git. It does not synchronize them to the VPS.

The VPS closing scheduler runs at 17.45, 19.00, 21.30 and 22.45 WIB on weekdays, with the configured exchange calendar. It imports prices and the index, clears API caches, and records the five-session original and calibrated P10 snapshot after price coverage passes validation. Existing snapshots are retained.

The Windows task `Market Labs Local Closing` is disabled. Its scripts are retained as a fallback. Running `install-local-closing.ps1` enables that fallback, so use it only when intentionally switching to local collection. The local task requires an interactive Windows login and SSH access through Tailscale.

Keep `.env`, SSH keys, database dumps, application state, logs and snapshot CSVs outside Git. The VPS contains its own credentials and persistent data volumes.

## Cloudflare Tunnel and Access

The configured tunnel is `market-labs-sea-one`, ID `28e59ab1-595a-45ed-8865-fcc29b944eb0`. Its published application route matches `marketlabs.web.id` with every path and forwards requests to `http://100.117.130.117:3080`. Cloudflare manages the proxied DNS record pointing to `28e59ab1-595a-45ed-8865-fcc29b944eb0.cfargotunnel.com`. The assigned nameservers are `aida.ns.cloudflare.com` and `leonidas.ns.cloudflare.com`.

The systemd unit `cloudflared-market-labs.service` runs independently of Docker Compose and starts on boot. The existing token file at `/home/ubuntu/.config/cloudflared/market-labs.token` is readable only by its owner, `ubuntu`, with mode `0600`. Obtain a replacement token through the Cloudflare dashboard when restoring the service. Keep the token outside the repository.

The Access application `Market Labs`, ID `e5d163d5-b8c1-45c8-ba6b-0a9b178fad81`, covers the whole hostname, including `/api/*`. Its `Owner email only` Allow policy, ID `1c1170dc-f5a4-4020-8107-d91a687d8be2`, includes only `faizalajiwibowo7@gmail.com`. Login uses the Cloudflare identity provider and the configured application session duration is 24 hours. Manage these settings through the Cloudflare dashboard.

The initial checks confirmed a healthy tunnel, an HTTP redirect to HTTPS, and Access login redirects for the application root, Chart and API endpoints. The browser test after authentication was blocked by local DNS resolution, so successful loading of the application after login still needs verification.

Public self-service registration is a proposed future change. The current configuration restricts access to the owner email.
