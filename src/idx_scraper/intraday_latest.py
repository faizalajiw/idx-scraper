from datetime import datetime, time, timedelta
from math import isfinite

from . import db
from .client import IDXClient
from .coerce import as_float
from .health import expected_trading_date
from .logging_setup import say
from .timeutil import WIB


def ensure_table(conn):
    conn.execute("""create table if not exists research.intraday_latest (
        code text primary key, session date not null, captured_at timestamptz not null,
        price double precision not null check(price > 0), percent double precision,
        volume double precision, value double precision)""")


def validate_payload(raw, day, expected_codes):
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        raise ValueError("Intraday source has no data array")
    result = []
    seen = set()
    for item in raw["data"]:
        code = item.get("StockCode")
        if code not in expected_codes:
            continue
        if code in seen or str(item.get("Date", ""))[:10] != day.isoformat():
            raise ValueError("Duplicate ticker or wrong source session")
        seen.add(code)
        price = as_float(item.get("Close"))
        if price is None or not isfinite(price) or price <= 0:
            raise ValueError(f"Invalid intraday price for {code}")
        previous = as_float(item.get("Previous"))
        if previous is not None and (not isfinite(previous) or previous < 0):
            raise ValueError(f"Invalid intraday previous price for {code}")
        percent = (price / previous - 1) * 100 if previous and previous > 0 else None
        volume, value = (as_float(item.get(k)) for k in ("Volume", "Value"))
        if any(v is not None and (not isfinite(v) or v < 0) for v in (volume, value)):
            raise ValueError(f"Invalid intraday activity for {code}")
        result.append((code, price, percent, volume, value))
    if not expected_codes or len(result) < 0.95 * len(expected_codes):
        raise ValueError(f"Intraday coverage {len(result)}/{len(expected_codes)} below 95%")
    return result


def capture_latest():
    now = datetime.now(WIB)
    if expected_trading_date(now) != now.date() or not time(9) <= now.time() < time(16):
        return
    with db.connect(autocommit=False) as conn:
        if not conn.execute("select pg_try_advisory_xact_lock(682401225)").fetchone()[0]:
            return
        codes = {
            row[0]
            for row in conn.execute(
                "select distinct code from research.prices_pit where trade_date = "
                "(select max(trade_date) from research.prices_pit)"
            ).fetchall()
        }
        client = IDXClient()
        try:
            raw = client._get_json(
                "/primary/TradingSummary/GetStockSummary?date=" + now.strftime("%Y%m%d")
            )
        finally:
            client.close()
        rows = validate_payload(raw, now.date(), codes)
        captured = datetime.now(WIB)
        if captured.date() != now.date() or captured - now > timedelta(minutes=5):
            raise ValueError("Intraday collection exceeded freshness window")
        ensure_table(conn)
        with conn.cursor() as cur:
            cur.executemany(
                "insert into research.intraday_latest(code,session,captured_at,price,percent,volume,value) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict(code) do update set "
                "session=excluded.session,captured_at=excluded.captured_at,price=excluded.price,"
                "percent=excluded.percent,volume=excluded.volume,value=excluded.value "
                "where excluded.captured_at > intraday_latest.captured_at",
                [
                    (code, now.date(), captured, price, percent, volume, value)
                    for code, price, percent, volume, value in rows
                ],
            )
        conn.execute("delete from research.intraday_latest where not(code=any(%s))", (list(codes),))
    say(f"Intraday {captured.isoformat()}: {len(rows)}/{len(codes)} latest snapshots saved")


def read_latest():
    from .api.cache import research_cache_once

    return research_cache_once("intraday-latest", _read_latest, ttl=30) or {}


def _read_latest():
    from .api.database import get_cursor

    now = datetime.now(WIB)
    with get_cursor() as cur:
        cur.execute("select to_regclass('research.intraday_latest') as relation")
        if cur.fetchone()["relation"] is None:
            return {}
        cur.execute(
            "select code,price,percent,captured_at from research.intraday_latest "
            "where session=%s and captured_at <= %s",
            (now.date(), now),
        )
        return {
            r["code"]: dict(
                price=r["price"],
                percent=r["percent"],
                captured_at=r["captured_at"],
                stale=now - r["captured_at"] > timedelta(minutes=110),
            )
            for r in cur.fetchall()
        }
