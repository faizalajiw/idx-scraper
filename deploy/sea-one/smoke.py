"""Read-only smoke tests through the private Market Labs reverse proxy."""

import json
import sys
from urllib.error import HTTPError
from urllib.request import urlopen

base = sys.argv[1]


def request(path):
    with urlopen(base + path, timeout=120) as response:
        return response.headers.get_content_type(), response.read()


def api(path):
    content_type, body = request(path)
    if content_type != "application/json":
        raise RuntimeError(f"Expected JSON at {path}; received {content_type}.")
    return json.loads(body)


for route in ("/", "/chart/BBCA", "/pantau"):
    content_type, body = request(route)
    if content_type != "text/html" or b"/_app/immutable/" not in body:
        raise RuntimeError(f"SPA response for {route} is missing.")

freshness = api("/api/freshness")
screener = api("/api/screener/value")
try:
    api("/api/watchlist")
except HTTPError as exc:
    if exc.code != 401:
        raise
else:
    raise RuntimeError("Watchlist accepted a request without an Access session.")
technical = api("/api/stocks/BBCA/technical")
manifest = api("/logos/manifest.json")
content_type, png = request("/logos/BBCA.png")
if not (
    freshness.get("panel_latest")
    and screener.get("stock_count", 0) > 0
    and technical.get("bars")
    and manifest.get("entries")
    and content_type == "image/png"
    and png.startswith(b"\x89PNG\r\n\x1a\n")
):
    raise RuntimeError("Market Labs data or logo smoke check failed.")
sys.stdout.write(
    f"Smoke check passed for session {freshness['panel_latest']}; Watchlist requires login.\n"
)
