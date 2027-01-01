# Sea One deployment

This directory versions the production deployment files used at `/home/ubuntu/market-labs` on Sea One. The public hostname is `https://marketlabs.web.id`, protected by Cloudflare Access. The origin is reachable through Tailscale at `http://100.117.130.117:3080`.

The deployment timer checks `main` in idx-scraper and idx-web every two minutes. Changes to `dev` are ignored. A successful build must pass health and smoke checks before the deployed image revisions are saved. A failed release restores the previous image revisions.

Deployment configuration files in this directory are maintained separately from application releases. The current auto-deploy script reads its configuration from the VPS directory. Committing changes here records them in Git. It does not synchronize them to the VPS.

The VPS closing scheduler runs at 16.30, 17.00, 19.00 and 20.00 WIB on weekdays, with the configured exchange calendar. Its startup catch-up window begins at 16.30 and ends at 23.00 WIB. It imports prices and the index, clears API caches, and records the five-session original and calibrated P10 snapshot after price coverage passes validation. Existing snapshots are retained. The scheduler script is mounted read-only from `deploy_eod.py` on the VPS so container recreation uses the installed schedule.

The live intraday sweep runs inside the API process on exchange days between 09.00 and 16.00 WIB. IDX's whole-market summary is EOD-only, so prices are polled one ticker at a time through `GetTradingInfoDaily` for the top 60 names by turnover plus 20 movers (`IDX_LIVE_TOP`). Each sweep appends tick history to `research.intraday_ticks` and upserts the latest quote per ticker into `research.intraday_latest`. Coverage is the liquid universe, not every listed emiten, because IDX rate-limits that endpoint near one request per second. API reads are cached for 30 seconds and return an empty intraday map until the table exists.

Screener shows the intraday price and collection time alongside the closing price. Collection time describes when Market Labs fetched the response. The source summary provides a session date, so freshness of individual trades during the session still requires verification against a live source. Snapshots older than 110 minutes are marked delayed. Previous-day intraday rows are excluded from the response.

Closing retries check stocks, the official index and the immutable P10 snapshot separately. A complete closing requires both stock coverage and the index. Identical raw and quarantined payloads are skipped during retries. Deploy the backend and frontend changes together, then install the matching scheduler file on the VPS. Intraday source availability during exchange hours is an outstanding production verification.

The Windows task `Market Labs Local Closing` is disabled. Its scripts are retained as a fallback. Running `install-local-closing.ps1` enables that fallback, so use it only when intentionally switching to local collection. The local task requires an interactive Windows login and SSH access through Tailscale.

Keep `.env`, SSH keys, database dumps, application state, logs and snapshot CSVs outside Git. The VPS contains its own credentials and persistent data volumes.

## Top Picks journal

The journal reads the current trial snapshot and one archived result per signal date under
`state/top-picks-journal`. Back up this directory with the rest of the application state.
Install `archive-top-picks.py` beside the installed trial publisher before updating that publisher
from `publish-top-picks-trial.sh`. Keep the existing publisher arguments and schedule. The
`--publish-only` argument seeds the archive from the existing published snapshot and trial result
without running the trial evaluator. The application deployment timer does not install these files.

## Cloudflare Tunnel and Access

The configured tunnel is `market-labs-sea-one`, ID `28e59ab1-595a-45ed-8865-fcc29b944eb0`. Its published application route matches `marketlabs.web.id` with every path and forwards requests to `http://100.117.130.117:3080`. Cloudflare manages the proxied DNS record pointing to `28e59ab1-595a-45ed-8865-fcc29b944eb0.cfargotunnel.com`. The assigned nameservers are `aida.ns.cloudflare.com` and `leonidas.ns.cloudflare.com`.

The systemd unit `cloudflared-market-labs.service` runs independently of Docker Compose and starts on boot. The existing token file at `/home/ubuntu/.config/cloudflared/market-labs.token` is readable only by its owner, `ubuntu`, with mode `0600`. Obtain a replacement token through the Cloudflare dashboard when restoring the service. Keep the token outside the repository.

The Access application `Market Labs`, ID `e5d163d5-b8c1-45c8-ba6b-0a9b178fad81`, protects `/api/*` and uses Google and One-time PIN with a 24-hour session. Review the active Allow policy and public path overrides in the Cloudflare dashboard.

Before releasing personal Watchlists, set `IDX_ACCESS_AUDIENCE` in the Sea One Compose environment to the application's **Application Audience (AUD) Tag** from Cloudflare Access. The application ID above is a separate value. Update the installed `compose.yaml` and `smoke.py` together with the release. The Watchlist endpoint requires a valid Access user token. The private-origin smoke test expects HTTP 401 without one.

Personal lists start empty and persist in `state/personal-watchlists.sqlite3`. Include this file in state backups. The existing `state/watchlist.env` remains available for legacy config and is not copied into personal accounts.

The initial checks confirmed a healthy tunnel, an HTTP redirect to HTTPS, and Access login redirects for the application root, Chart and API endpoints. The browser test after authentication was blocked by local DNS resolution, so successful loading of the application after login still needs verification.

Public self-service registration is a proposed future change. The current configuration restricts access to the owner email.
