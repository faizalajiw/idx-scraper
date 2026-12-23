# Sea One deployment

This directory versions the production deployment files used at `/home/ubuntu/market-labs` on Sea One. The running application is private through Tailscale at `http://100.117.130.117:3080`.

The deployment timer checks `main` in idx-scraper and idx-web every two minutes. Changes to `dev` are ignored. A successful build must pass health and smoke checks before the deployed image revisions are saved. A failed release restores the previous image revisions.

Deployment configuration files in this directory are maintained separately from application releases. The current auto-deploy script reads its configuration from the VPS directory. Committing changes here records them in Git. It does not synchronize them to the VPS.

The VPS closing scheduler runs at 17.45, 19.00, 21.30 and 22.45 WIB on weekdays, with the configured exchange calendar. It imports prices and the index, clears API caches, and records the five-session original and calibrated P10 snapshot after price coverage passes validation. Existing snapshots are retained.

The Windows task `Market Labs Local Closing` is disabled. Its scripts are retained as a fallback. Running `install-local-closing.ps1` enables that fallback, so use it only when intentionally switching to local collection. The local task requires an interactive Windows login and SSH access through Tailscale.

Keep `.env`, SSH keys, database dumps, application state, logs and snapshot CSVs outside Git. The VPS contains its own credentials and persistent data volumes.
