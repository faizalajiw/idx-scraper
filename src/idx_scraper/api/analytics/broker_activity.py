"""broker_activity: pecahan api/analytics.py (FAI-19)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from ...research import broker_activity as ba
from ..broker_scores import _broker_activity_meta, broker_activity_snapshot
from ..cache import _research_cache_get, _research_cache_put
from ..services import get_broker_concentration
from ._common import _f
from ._peers import _sector_peers


def _broker_activity_empty(market: dict[str, Any], reason: str) -> dict[str, Any]:
    """Payload saat skor belum bisa dibentuk — eksplisit, tanpa angka rekaan."""
    return {
        "as_of": None,
        "validated": False,
        "reason": reason,
        "horizon": None,
        "ic_run_date": None,
        "eligible_count": 0,
        "factors": [],
        "rows": [],
        "market": market,
    }


def get_broker_activity(limit: int = 25) -> dict[str, Any]:
    """Skor aktivitas broker per emiten + konsentrasi broker pasar.

    Membaca ``broker_activity_snapshot`` (satu hitung bersama Screener & Hold
    Check) lalu menambahkan nama/perubahan harga, urutan, dan struktur broker
    pasar. Kalau skor belum tervalidasi, ``validated`` False dan ``rows`` kosong:
    halaman menampilkan status "belum tervalidasi" alih-alih skor tanpa dasar.
    """
    limit = max(1, min(limit, 200))
    cache_key = f"broker_activity:{limit}"
    cached = _research_cache_get(cache_key)
    if cached is not None:
        return cached

    market = get_broker_concentration(limit=10)
    snap = broker_activity_snapshot()
    scored: pd.DataFrame = snap["scores"]
    as_of = snap["as_of"]

    def _empty(reason: str) -> dict[str, Any]:
        out = _broker_activity_empty(market, reason)
        out["ic_run_date"] = snap["ic_run_date"]
        out["horizon"] = snap["horizon"]
        out["factors"] = snap["factors"]
        out["eligible_count"] = snap["eligible_count"]
        out["as_of"] = str(as_of.date()) if as_of is not None else None
        _research_cache_put(cache_key, out)
        return out

    if not snap["validated"]:
        return _empty(snap["reason"] or "Skor aktivitas broker belum tervalidasi.")
    if scored.empty:
        return _empty(snap["reason"] or "Belum ada emiten dengan data aliran cukup.")

    top = scored.sort_values("score", ascending=False).head(limit)
    meta = _broker_activity_meta(top["code"].tolist(), as_of)

    rows = []
    for _, r in top.iterrows():
        code = str(r["code"])
        m = meta.get(code, {})
        rows.append(
            {
                "code": code,
                "name": m.get("name"),
                "close": m.get("close") if m.get("close") is not None else _f(r["close"]),
                "change": m.get("change"),
                "percent": m.get("percent"),
                "score": round(float(r["score"]), 1),
                "coverage": round(float(r["coverage"]), 2),
                "drivers": list(r["drivers"]),
            }
        )

    out = {
        "as_of": str(as_of.date()) if as_of is not None else None,
        "validated": True,
        "reason": None,
        "horizon": snap["horizon"],
        "ic_run_date": snap["ic_run_date"],
        "eligible_count": snap["eligible_count"],
        "factors": snap["factors"],
        "rows": rows,
        "market": market,
    }
    _research_cache_put(cache_key, out)
    return out


def get_stock_broker_activity(code: str, lookback: int = 60) -> dict[str, Any]:
    """Skor aktivitas broker SATU emiten + riwayat skor & driver-nya.

    Nilai terkini dibaca dari snapshot pasar supaya PERSIS sama dengan angka di
    halaman ranking. Riwayatnya dihitung ulang per tanggal dari panel yang sama
    (``research.broker_activity.composite_score_history``) — tiap tanggal
    di-score terhadap pasar HARI ITU, jadi garis riwayatnya sebanding antar waktu
    dan tidak tergeser oleh perubahan pasar hari ini.

    Emiten yang tidak masuk cross-section terakhir tetap mendapat riwayat;
    ``current`` None berarti "tidak ada skor untuk hari terakhir", bukan nol.
    """
    code = code.strip().upper()
    lookback = max(2, min(lookback, 250))
    cache_key = f"broker_activity_stock:{code}:{lookback}"
    cached = _research_cache_get(cache_key)
    if cached is not None:
        return cached

    snap = broker_activity_snapshot()

    as_of = snap["as_of"]
    out: dict[str, Any] = {
        "code": code,
        "as_of": str(as_of.date()) if as_of is not None else None,
        "validated": bool(snap["validated"]),
        "reason": snap["reason"],
        "horizon": snap["horizon"],
        "ic_run_date": snap["ic_run_date"],
        "eligible_count": snap["eligible_count"],
        "sector": None,
        "current": None,
        "history": [],
    }

    if not snap["validated"]:
        _research_cache_put(cache_key, out)
        return out

    history = ba.composite_score_history(snap["panel"], snap["factors"], code, lookback=lookback)
    out["history"] = [
        {
            "date": str(pd.Timestamp(r["date"]).date()),
            "score": round(float(r["score"]), 1),
            "coverage": round(float(r["coverage"]), 2),
            "drivers": list(r["drivers"]),
            # Baseline pasar hari itu — garis pembanding di chart timeline.
            "market_median": round(float(r["market_median"]), 1)
            if r.get("market_median") is not None and pd.notna(r["market_median"])
            else None,
        }
        for _, r in history.iterrows()
    ]

    scores: pd.DataFrame = snap["scores"]
    if not scores.empty and (scores["code"] == code).any():
        ordered = scores.sort_values("score", ascending=False).reset_index(drop=True)
        universe = len(ordered)
        rank = int(ordered.index[ordered["code"] == code][0]) + 1
        row = ordered.loc[rank - 1]
        out["current"] = {
            "score": round(float(row["score"]), 1),
            "coverage": round(float(row["coverage"]), 2),
            "rank": rank,
            "universe": universe,
            # 1.0 = peringkat teratas; 0.0 = terbawah.
            "percentile": round(1.0 - (rank - 1) / max(universe, 1), 4),
            "drivers": list(row["drivers"]),
        }
        out["sector"] = _sector_peers(code, scores, as_of)

    _research_cache_put(cache_key, out)
    return out
