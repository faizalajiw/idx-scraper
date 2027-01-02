"""FastAPI application entrypoint.

Run locally (dev, dengan reload):
    uvicorn idx_scraper.api.app:app --reload --port 8000

Untuk layanan yang harus hidup terus (task harian `IDX-API`), jangan pakai
perintah di atas: accept-loop proactor Windows mematikan pendengar pada
`WinError 64` dan menyisakan zombie tanpa port. Gunakan
`python -m idx_scraper.api.serve --port 8000` (loop Selector + pengawas; lihat
`api/serve.py`).

The scheduler ingests market data. This API serves market analytics and
manages the watchlist for Market Labs.
"""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .database import close_pool, init_pool
from .routes import aliran, emiten, paper, pasar, riset


async def lifespan(app: FastAPI):
    init_pool()
    yield
    close_pool()


app = FastAPI(
    title="IDX Scraper API",
    version="0.1.0",
    description="Market data, chart analytics, and watchlist for Market Labs.",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)


def _resolve_codes(codes: str | None) -> list[str]:
    if codes:
        return list(dict.fromkeys(c.strip().upper() for c in codes.split(",") if c.strip()))
    return settings.watchlist


def _parse_optional_date(value: str | None, field: str) -> date | None:
    """Parse a YYYY-MM-DD query/body value, or None when absent."""
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{field} harus format YYYY-MM-DD") from None


pasar.route.register(
    app,
    paths={"/health", "/api/freshness", "/api/market/overview", "/api/market/leaders"},
)
emiten.route.register(
    app,
    paths={
        "/api/search",
        "/api/account",
        "/api/watchlist",
        "/api/watchlist/alerts",
        "/api/watchlist/pattern-history/{code}",
        "/api/watchlist/alert-performance",
        "/api/watchlist/alerts/{code}",
        "/api/watchlist/{code}",
        "/api/stocks/{code}/history",
        "/api/stocks/{code}/technical",
        "/api/stocks/{code}/fundamentals",
    },
)
aliran.route.register(app, paths={"/api/foreign-flow", "/api/smart-money/patterns"})
paper.route.register(
    app,
    paths={
        "/api/paper/positions",
        "/api/paper/positions/{position_id}/close",
        "/api/paper/positions/{position_id}/setup",
    },
)
riset.route.register(
    app,
    paths={
        "/api/cache/clear",
        "/api/screener/value",
        "/api/screener/top-picks-trial",
        "/api/screener/top-picks-journal",
        "/api/chart-tools/{code}",
        "/api/screener/pattern-ranking",
        "/api/screener/smart-ranking",
        "/api/screener/relative-strength",
        "/api/screener/pattern-backtest",
    },
)
