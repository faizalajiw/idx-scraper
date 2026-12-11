"""Snapshot skor aktivitas broker — dipakai analytics dan services tanpa saling impor."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from .. import db
from ..coerce import as_float
from ..research import broker_activity as ba
from ..research.ic import build_factor_panel
from ..research.ic_history import WEIGHT_HORIZON
from ..timeutil import WIB
from .cache import _research_cache_get, _research_cache_put
from .database import get_cursor

# Jendela histori yang dibangun ulang untuk faktor aliran. 260 hari kalender
# (~178 hari bursa) menutup rolling 252 hari momentum DAN warmup 21 hari flow;
# panel IC penuh (~18 bulan) terlalu mahal untuk dibangun di jalur request.
_BROKER_ACTIVITY_LOOKBACK_DAYS = 260


def _broker_activity_meta(codes: list[str], as_of: Any) -> dict[str, dict[str, Any]]:
    """Nama + perubahan harga untuk emiten terpilih (satu query, bukan per kode)."""
    if not codes or as_of is None:
        return {}
    day = as_of.date() if hasattr(as_of, "date") else as_of
    with get_cursor() as cur:
        cur.execute(
            """select code, name, close, change, percent
               from research.latest_pit
               where trade_date = %s and code = any(%s)""",
            (day, codes),
        )
        return {
            str(r["code"]).upper(): {
                "name": r["name"],
                "close": as_float(r["close"]),
                "change": as_float(r["change"]),
                "percent": as_float(r["percent"]),
            }
            for r in cur.fetchall()
        }


def broker_activity_snapshot() -> dict[str, Any]:
    """Snapshot skor aktivitas broker terbaru — SATU hitung untuk semua konsumen.

    Dipakai tiga tempat: halaman Aktivitas Broker (`get_broker_activity`), filter
    Screener (`min_broker_score`), dan lapisan verdict Hold Check. Sengaja satu
    sumber supaya angka di ketiga halaman tidak pernah berbeda. Cache 1 jam
    (in-process, di-reset `clear_research_cache` tiap pipeline refresh).

    Returns dict:

    - ``validated``     : ada >= 1 faktor aliran yang lolos gate IC
    - ``reason``        : kenapa belum tervalidasi (None bila tervalidasi)
    - ``factors``       : hasil ``select_factors`` (termasuk yang gagal gate)
    - ``scores``        : DataFrame code/close/score/coverage/drivers; KOSONG bila
                          belum tervalidasi — jangan dipakai sebagai skor 0
    - ``by_code``       : {CODE: {score, coverage, drivers}} untuk lookup cepat

    Skor hanya dari faktor yang lolos gate (|mean IC| >= 0,05 & |ICIR| >= 0,5),
    arah mengikuti tanda IC — lihat ``research.broker_activity``.
    """
    cached = _research_cache_get("broker_activity_snapshot")
    if cached is not None:
        return cached

    horizon = WEIGHT_HORIZON  # horizon acuan bobot, sama dengan IC bulanan
    snap: dict[str, Any] = {
        "as_of": None,
        "horizon": horizon,
        "ic_run_date": None,
        "validated": False,
        "reason": (
            "Belum ada run IC tersimpan. Jalankan `idx ic` agar faktor aliran "
            "bisa diuji dan diberi bobot."
        ),
        "eligible_count": 0,
        "factors": [],
        "scores": pd.DataFrame(),
        "by_code": {},
        # Panel penuh disimpan supaya endpoint per-emiten bisa menghitung riwayat
        # per tanggal TANPA query ulang. Preseden yang sama: _event_study_bundle
        # juga menyimpan panelnya di cache.
        "panel": pd.DataFrame(),
    }

    dsn = db.dsn() if db.tersedia() else None
    if not dsn:
        snap["reason"] = "DATABASE_URL belum diisi"
        _research_cache_put("broker_activity_snapshot", snap)
        return snap

    # 1) Baris IC run terbaru -> faktor mana yang lolos gate.
    latest_run = None
    ic_rows: list[dict[str, Any]] = []
    with get_cursor() as cur:
        cur.execute("select to_regclass('research.factor_ic_history') as t")
        reg = cur.fetchone()
        if reg and reg["t"]:
            cur.execute("select max(run_date) as d from research.factor_ic_history")
            row = cur.fetchone()
            latest_run = row["d"] if row else None
        if latest_run:
            cur.execute(
                """select factor, horizon, mean_ic, icir, t_stat, hit_rate, n_days
                   from research.factor_ic_history
                   where run_date = %s""",
                (latest_run,),
            )
            ic_rows = [
                {
                    "factor": r["factor"],
                    "horizon": int(r["horizon"]),
                    "mean_ic": as_float(r["mean_ic"]),
                    "icir": as_float(r["icir"]),
                    "t_stat": as_float(r["t_stat"]),
                    "hit_rate": as_float(r["hit_rate"]),
                    "n_days": int(r["n_days"]) if r["n_days"] is not None else None,
                }
                for r in cur.fetchall()
            ]

    snap["ic_run_date"] = str(latest_run) if latest_run else None
    selected = ba.select_factors(ic_rows, horizon=horizon)
    snap["factors"] = selected

    active = ba.eligible_factors(selected)
    if not active:
        if ic_rows:
            snap["reason"] = (
                "Tidak ada faktor aliran/order-book yang lolos gate "
                "(|IC| >= 0,05 & |ICIR| >= 0,5) pada run IC terakhir, jadi skor "
                "akumulasi belum bisa dibentuk."
            )
        _research_cache_put("broker_activity_snapshot", snap)
        return snap

    # 2) Nilai faktor terbaru per emiten (satu hari bursa untuk semua kode).
    start = (datetime.now(WIB) - timedelta(days=_BROKER_ACTIVITY_LOOKBACK_DAYS)).strftime(
        "%Y-%m-%d"
    )
    panel = build_factor_panel(dsn, start=start, min_history=60)
    latest, as_of = ba.latest_factor_rows(panel, [*ba.BROKER_FACTORS, "close"])
    scored = ba.composite_scores(latest, selected)

    snap["validated"] = True
    snap["eligible_count"] = len(active)
    snap["as_of"] = as_of
    snap["scores"] = scored
    snap["panel"] = panel
    snap["by_code"] = {
        str(r["code"]): {
            "score": round(float(r["score"]), 1),
            "coverage": round(float(r["coverage"]), 2),
            "drivers": list(r["drivers"]),
        }
        for _, r in scored.iterrows()
    }
    if scored.empty:
        # Tervalidasi tapi tidak ada emiten dengan histori cukup: skor tetap
        # kosong (bukan 0) — konsumen harus memperlakukannya sebagai "tidak ada".
        snap["reason"] = (
            "Faktor sudah tervalidasi, tapi belum ada emiten dengan cukup data "
            "aliran untuk dihitung (butuh histori flow >= 21 hari)."
        )
    _research_cache_put("broker_activity_snapshot", snap)
    return snap


def broker_scores_by_code() -> tuple[dict[str, dict[str, Any]], bool]:
    """Skor broker terbaru per emiten + status validasi (Screener & Hold Check).

    Nilai balikannya read-only: dict dalam snapshot di-cache dan dipakai bersama.
    """
    snap = broker_activity_snapshot()
    return dict(snap.get("by_code") or {}), bool(snap.get("validated"))
