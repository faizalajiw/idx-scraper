"""Pembanding emiten se-sektor untuk payload aktivitas broker."""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..broker_scores import _broker_activity_meta
from ..sector_map import FALLBACK_SECTOR, sector_for


def _sector_peers(
    code: str,
    scores: pd.DataFrame,
    as_of: Any,
    limit: int = 15,
) -> dict[str, Any] | None:
    """Skor emiten lain di sektor yang sama, dari cross-section terakhir.

    Pembanding diambil dari emiten yang SUDAH punya skor. Emiten sektor ini yang
    skornya belum terbentuk tidak muncul — bukan dianggap 0, karena "tidak ada
    data" dan "skornya jelek" adalah dua hal berbeda.

    Emiten di bucket fallback ``Lainnya`` ditandai ``comparable=False``:
    "Lainnya" bukan sektor, jadi membandingkan skor di dalamnya tidak berarti.
    Returns None kalau emiten tidak punya skor sama sekali.
    """
    if scores.empty or "code" not in scores.columns:
        return None
    if not (scores["code"] == code).any():
        return None

    sector = sector_for(code)
    if sector == FALLBACK_SECTOR:
        return {
            "name": sector,
            "comparable": False,
            "peer_count": 0,
            "my_rank": None,
            "median_score": None,
            "peers": [],
        }

    members = scores[scores["code"].map(lambda c: sector_for(str(c)) == sector)]
    if members.empty:
        return None

    ordered = members.sort_values("score", ascending=False).reset_index(drop=True)
    # Peringkat dihitung sebelum pemotongan daftar: emiten peringkat 18 harus
    # tetap dilaporkan 18 walau hanya 15 baris yang ditampilkan.
    pos = ordered.index[ordered["code"] == code]
    shown = ordered.head(limit)

    names = _broker_activity_meta([str(c) for c in shown["code"]], as_of)
    return {
        "name": sector,
        "comparable": True,
        "peer_count": len(members),
        "my_rank": int(pos[0]) + 1 if len(pos) else None,
        "median_score": round(float(members["score"].median()), 1),
        "peers": [
            {
                "code": str(r["code"]),
                "name": names.get(str(r["code"]), {}).get("name"),
                "score": round(float(r["score"]), 1),
                "coverage": round(float(r["coverage"]), 2),
                "is_self": str(r["code"]) == code,
            }
            for _, r in shown.iterrows()
        ],
    }
