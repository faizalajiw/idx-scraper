"""Rute per emiten: pencarian, watchlist, hold-check, sinyal, harga."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from psycopg.errors import UndefinedFunction

from idx_scraper import financial_filings, watchlist_store

from .. import analytics, personal_watchlist, services
from ..analytics.alert_performance import read_snapshot, summarize
from ..analytics.value_screen import get_value_screen, pattern_alert_history
from ..cache import research_cache_once
from ..database import get_cursor
from ..schemas import (
    HoldCheckResponse,
    Signal,
    StockSearchResult,
    TechnicalChart,
    WatchlistRow,
    WatchlistUpdate,
)
from ..schemas.financial_filings import FinancialHistory
from ..schemas.sinyal import WatchlistPriceRule
from ..watchlist_identity import AccessIdentity, access_identity, watchlist_owner
from ._shared import Router, _resolve_codes, settings

route = Router()
WatchlistOwner = Annotated[str | None, Depends(watchlist_owner)]


@route.get("/api/account")
def account(identity: Annotated[AccessIdentity | None, Depends(access_identity)]) -> dict:
    return {"email": identity.email if identity else None}


def _personal_codes(codes: list[str]) -> list[str]:
    clean = list(dict.fromkeys(code.strip().upper() for code in codes))
    if any(not re.fullmatch(r"[A-Z]{4}", code) for code in clean):
        raise HTTPException(422, "Kode saham harus terdiri dari empat huruf")
    return clean


def _personal_change(
    owner: str,
    *,
    add: tuple[str, ...] = (),
    replace: list[str] | None = None,
    remove: str | None = None,
) -> list[dict]:
    try:
        codes = personal_watchlist.change(owner, add=add, replace=replace, remove=remove)
    except ValueError as exc:
        raise HTTPException(404, "Kode saham tidak ada di watchlist") from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, "Watchlist sementara tidak tersedia") from exc
    return services.get_watchlist(codes)


@route.get("/api/stocks/{code}/fundamentals", response_model=FinancialHistory)
def financial_history(code: Annotated[str, Path(pattern=r"^[A-Za-z0-9]{4}$")]) -> dict:
    symbol = code.upper()
    try:
        filings = financial_filings.history(symbol, datetime.now(UTC))
    except UndefinedFunction as exc:
        raise HTTPException(status_code=503, detail="Histori laporan keuangan belum siap") from exc
    return {"code": symbol, "filings": filings}


@route.get("/api/search", response_model=list[StockSearchResult])
def search_stocks(
    q: str = Query(default="", max_length=50, description="Kode atau nama emiten"),
    limit: int = Query(default=10, ge=1, le=25),
) -> list[dict]:
    """Cari emiten by kode/nama — untuk command palette frontend.

    Query nama langsung dari research.latest_pit; murah karena tidak menghitung
    indikator. Q kosong = hasil kosong (bukan daftar penuh)."""
    return analytics.search_stocks(q, limit)


@route.get("/api/watchlist", response_model=list[WatchlistRow])
def watchlist(
    owner: WatchlistOwner,
    codes: str | None = Query(
        default=None, description="Comma-separated tickers for a quote lookup"
    ),
) -> list[dict]:
    if owner is not None and codes is None:
        try:
            saved = personal_watchlist.read(owner)
        except sqlite3.Error as exc:
            raise HTTPException(503, "Watchlist sementara tidak tersedia") from exc
        return services.get_watchlist(saved)
    if owner is not None:
        return services.get_watchlist(_personal_codes(codes.split(",") if codes else []))
    return services.get_watchlist(_resolve_codes(codes))


@route.post("/api/watchlist", response_model=list[WatchlistRow])
def add_to_watchlist(payload: WatchlistUpdate, owner: WatchlistOwner) -> list[dict]:
    if owner is not None:
        return _personal_change(owner, add=tuple(_personal_codes(payload.codes)))
    try:
        codes = watchlist_store.update_watchlist(add=payload.codes, remove=[])
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Cannot persist watchlist: {e}") from e
    settings.watchlist = codes  # keep the cached settings in sync
    return services.get_watchlist(codes)


@route.put("/api/watchlist", response_model=list[WatchlistRow])
def replace_watchlist(payload: WatchlistUpdate, owner: WatchlistOwner) -> list[dict]:
    if owner is not None:
        return _personal_change(owner, replace=_personal_codes(payload.codes))
    codes = list(dict.fromkeys(c.strip().upper() for c in payload.codes if c.strip()))
    if not codes:
        raise HTTPException(status_code=422, detail="codes must not be empty")
    try:
        codes = watchlist_store.write_watchlist(codes)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Cannot persist watchlist: {e}") from e
    settings.watchlist = codes
    return services.get_watchlist(codes)


@route.delete("/api/watchlist/{code}", response_model=list[WatchlistRow])
def remove_from_watchlist(code: str, owner: WatchlistOwner) -> list[dict]:
    symbol = code.strip().upper()
    if owner is not None:
        return _personal_change(owner, remove=symbol)
    if symbol not in watchlist_store.read_watchlist():
        raise HTTPException(status_code=404, detail=f"{symbol} is not in the watchlist")
    try:
        codes = watchlist_store.update_watchlist(add=[], remove=[symbol])
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Cannot persist watchlist: {e}") from e
    settings.watchlist = codes
    return services.get_watchlist(codes)


@route.get("/api/watchlist/alerts", response_model=dict[str, WatchlistPriceRule])
def watchlist_alerts(owner: WatchlistOwner) -> dict[str, dict]:
    try:
        return personal_watchlist.read_price_alerts(owner)
    except sqlite3.Error as exc:
        raise HTTPException(503, "Alert Watchlist sementara tidak tersedia") from exc


@route.get("/api/watchlist/alert-performance")
def watchlist_alert_performance(owner: WatchlistOwner) -> JSONResponse:
    snapshot = read_snapshot()
    if snapshot is None:
        return JSONResponse(None, headers={"Cache-Control": "private, no-store"})
    try:
        saved = (
            personal_watchlist.read(owner)
            if owner is not None
            else watchlist_store.read_watchlist()
        )
    except sqlite3.Error as exc:
        raise HTTPException(503, "Watchlist sementara tidak tersedia") from exc
    samples = [row for code in set(saved) for row in snapshot["by_code"].get(code, [])]
    return JSONResponse(
        {k: snapshot[k] for k in ("date", "start", "stocks", "market")}
        | {"watchlist": summarize(samples)},
        headers={"Cache-Control": "private, no-store"},
    )


@route.get("/api/watchlist/pattern-history/{code}")
def watchlist_pattern_history(
    code: Annotated[str, Path(pattern=r"^[A-Z]{4}$")], owner: WatchlistOwner
):
    try:
        saved = (
            personal_watchlist.read(owner)
            if owner is not None
            else watchlist_store.read_watchlist()
        )
    except sqlite3.Error as exc:
        raise HTTPException(503, "Watchlist sementara tidak tersedia") from exc
    if code not in saved:
        raise HTTPException(404, "Saham tidak ada di Watchlist")
    screen = get_value_screen()
    day = screen.price_date
    if not day:
        raise HTTPException(404, "Sesi penutupan belum tersedia")
    return research_cache_once(
        f"pattern-alert-history:{code}:{day}", lambda: pattern_alert_history(code, day)
    )


@route.put("/api/watchlist/alerts/{code}", status_code=204)
def set_watchlist_alert(
    code: Annotated[str, Path(pattern=r"^[A-Z]{4}$")],
    payload: WatchlistPriceRule,
    owner: WatchlistOwner,
) -> None:
    try:
        saved = personal_watchlist.set_price_alert(owner, code, payload.level, payload.direction)
    except sqlite3.Error as exc:
        raise HTTPException(503, "Alert Watchlist sementara tidak tersedia") from exc
    if not saved:
        raise HTTPException(404, "Kode saham tidak ada di watchlist")


@route.delete("/api/watchlist/alerts/{code}", status_code=204)
def delete_watchlist_alert(
    code: Annotated[str, Path(pattern=r"^[A-Z]{4}$")], owner: WatchlistOwner
) -> None:
    try:
        personal_watchlist.delete_price_alert(owner, code)
    except sqlite3.Error as exc:
        raise HTTPException(503, "Alert Watchlist sementara tidak tersedia") from exc


@route.get("/api/hold-check", response_model=HoldCheckResponse)
def hold_check(
    codes: str | None = Query(
        default=None, description="Comma-separated tickers; defaults to IDX_WATCHLIST"
    ),
    min_days: int = Query(default=40, ge=1, le=500),
) -> dict:
    """Combined technical + valuation "still worth holding" verdict per ticker."""
    resolved = _resolve_codes(codes)
    items = services.get_hold_check(resolved, min_days=min_days)
    from . import analytics

    with get_cursor() as cur:
        date = analytics._latest_eod_date(cur)
    return {
        "date": date,
        "items": items,
        "generated_at": datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="seconds"),
    }


@route.get("/api/signals", response_model=list[Signal])
def signals(
    codes: str | None = Query(
        default=None, description="Comma-separated tickers; defaults to IDX_WATCHLIST"
    ),
    min_days: int = Query(default=25, ge=1, le=500),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict]:
    resolved = _resolve_codes(codes)[:limit]
    return services.get_signals(resolved, min_days=min_days)


@route.get("/api/stocks/{code}/history")
def price_history(
    code: str,
    limit: int = Query(default=60, ge=1, le=1000),
) -> list[dict]:
    rows = services.get_price_history(code.upper(), limit=limit)
    if not rows:
        raise HTTPException(status_code=404, detail=f"No price history for {code.upper()}")
    return rows


@route.get("/api/stocks/{code}/technical", response_model=TechnicalChart)
def technical_chart(code: str) -> dict:
    result = services.get_technical_chart(code.upper())
    if not result["bars"]:
        raise HTTPException(status_code=404, detail=f"No chart data for {code.upper()}")
    return result
