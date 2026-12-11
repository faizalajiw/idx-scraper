"""Fitur komponen skor satu emiten (pure)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .param import (
    BREAKOUT_NEAR_HIGH_PCT,
    COMPONENT_NOTES,
    HIGH_VOL_DAILY,
    MOM20_STRONG_PCT,
    PATTERN_COMPONENTS,
    RSI_HEALTHY_HIGH,
    RSI_HEALTHY_LOW,
    RSI_OVERBOUGHT,
    RSI_PULLBACK_LOW,
    RSI_WEAK,
    VALUE_LARGE,
    Z_EXTENDED,
    Z_MID,
    _b,
    _f,
)


def candidate_features(
    metrics: Mapping[str, Any],
    *,
    setup: str | None = None,
) -> dict[str, float]:
    """Bendera komponen skor satu emiten (pure) — 0.0/1.0 per komponen.

    Ini **definisi tunggal** komponen: dipakai ``score_candidate`` saat menyusun
    skor, dan dipakai ``research.score_eval`` saat mengukur edge tiap komponen
    secara walk-forward. Kalau keduanya berbeda, bobot hasil ukur tidak lagi
    menggambarkan skor yang benar-benar dipakai.

    Semua fitur memakai ambang absolut (tanpa cross-section hari itu) supaya
    nilainya sama baik saat dinilai se-pasar maupun saat dinilai satu emiten.
    ``setup`` = gaya entry dari ``entry_plan`` (opsional; bila None, setup tidak
    memberi poin).
    """
    rsi = _f(metrics.get("rsi"))
    z = _f(metrics.get("z_score"))
    mom = _f(metrics.get("mom_20d"))
    vol_d = _f(metrics.get("vol_daily"))
    value = _f(metrics.get("value"))
    dist = _f(metrics.get("dist_52w_pct"))
    vr = _f(metrics.get("vol_ratio"))
    signal = metrics.get("signal")
    trend_up = _b(metrics.get("trend_up"))

    feats: dict[str, float] = {name: 0.0 for name in COMPONENT_NOTES}

    feats["signal_buy"] = 1.0 if signal == "BUY" else 0.0
    feats["signal_hold"] = 1.0 if signal == "HOLD" else 0.0
    feats["trend_up"] = 1.0 if trend_up else 0.0
    if rsi is not None:
        feats["rsi_healthy"] = 1.0 if RSI_HEALTHY_LOW <= rsi <= RSI_HEALTHY_HIGH else 0.0
        feats["rsi_pullback"] = (
            1.0 if trend_up and RSI_PULLBACK_LOW <= rsi < RSI_HEALTHY_LOW else 0.0
        )
        feats["rsi_overbought"] = 1.0 if rsi > RSI_OVERBOUGHT else 0.0
        feats["rsi_weak"] = 1.0 if rsi < RSI_WEAK else 0.0
    feats["near_52w_high"] = 1.0 if dist is not None and dist >= BREAKOUT_NEAR_HIGH_PCT else 0.0
    feats["vol_expansion"] = 1.0 if vr is not None and vr >= 1.5 else 0.0
    feats["mom20_strong"] = 1.0 if mom is not None and mom >= MOM20_STRONG_PCT else 0.0
    feats["high_volatility"] = 1.0 if vol_d is not None and vol_d >= HIGH_VOL_DAILY else 0.0
    if z is not None:
        feats["z_extended"] = 1.0 if z >= Z_EXTENDED else 0.0
        feats["z_mid"] = 1.0 if Z_MID <= z < Z_EXTENDED else 0.0
    feats["value_large"] = 1.0 if value is not None and value >= VALUE_LARGE else 0.0
    feats["setup_pullback"] = 1.0 if setup == "pullback" else 0.0
    feats["setup_breakout"] = 1.0 if setup == "breakout" else 0.0

    for pid in metrics.get("pattern_buy") or ():
        comp = PATTERN_COMPONENTS.get(str(pid))
        if comp:
            feats[comp] = 1.0
    for pid in metrics.get("pattern_sell") or ():
        comp = PATTERN_COMPONENTS.get(str(pid))
        if comp:
            feats[comp] = 1.0
    return feats
