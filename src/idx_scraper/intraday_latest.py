"""Latest intraday quote per code, written by the live per-code sweep.

IDX's whole-market ``GetStockSummary`` is EOD-only: during the session a request
for today returns zero rows. The only live feed is ``GetTradingInfoDaily`` per
code, which ``live_capture`` polls; it writes the tick history there and the
latest row per code here for the screener.
"""

from datetime import datetime, timedelta

from .timeutil import WIB


def ensure_table(conn):
    conn.execute("""create table if not exists research.intraday_latest (
        code text primary key, session date not null, captured_at timestamptz not null,
        price double precision not null check(price > 0), percent double precision,
        volume double precision, value double precision)""")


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
