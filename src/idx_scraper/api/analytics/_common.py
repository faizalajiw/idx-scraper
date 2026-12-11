"""Helper bersama analytics: koersi angka, tanggal, dan indeks terakhir.

Cache in-process tinggal di ``api.cache`` supaya lapisan services bisa memakainya
tanpa mengimpor paket analytics.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import pandas as pd

from ...timeutil import WIB

logger = logging.getLogger(__name__)


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None and pd.notna(v) else None
    except (TypeError, ValueError):
        return None


def _today() -> str:
    return datetime.now(WIB).strftime("%Y-%m-%d")


def _latest_eod_date(cur: Any) -> str | None:
    cur.execute("select max(trade_date) as d from research.latest_pit")
    row = cur.fetchone()
    return str(row["d"]) if row and row["d"] else None


def _norm_date(value: Any) -> str:
    """'YYYYMMDD' -> 'YYYY-MM-DD'; ISO/date passes through as ISO string."""
    s = str(value)
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s[:10] if len(s) >= 10 else s


def _latest_index(cur: Any, code: str = "COMPOSITE") -> dict[str, Any] | None:
    cur.execute(
        """select close, change, percent, current, captured_at from index_quotes
           where code = %s and close is not null and close > 0
           order by captured_at desc limit 1""",
        (code,),
    )
    r = cur.fetchone()
    if not r:
        return None
    return {
        "close": _f(r["close"]),
        "change": _f(r["change"]),
        "percent": _f(r["percent"]),
        "current": _f(r["current"]),
        "captured_at": r["captured_at"].isoformat() if r["captured_at"] else None,
    }
