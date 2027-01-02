from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.breakout_confirmation import breakout_evaluator
from idx_scraper.api.analytics.value_screen import PriceBar


@pytest.mark.parametrize("side, sign", [("up", 1), ("down", -1)])
def test_validation_uses_breakout_session_and_excludes_stock_from_sector(side, sign):
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(23)]
    histories = {}
    for code, change in {"SELF": 2, "ONE": 1, "TWO": 1, "THREE": 1, "REST": -1}.items():
        histories[code] = [
            PriceBar(
                day, 100, 100, 100 + sign * change * max(0, i - 15), volume=150 if i == 20 else 100
            )
            for i, day in enumerate(days)
        ]
    future = histories["SELF"][-1]
    histories["SELF"][-1] = future._replace(close=9999, volume=9999)
    evaluator = breakout_evaluator(
        histories,
        {code: "other" if code == "REST" else "sector" for code in histories},
        days,
    )
    event = dict(kind="Rectangle", state="retest", direction=side, confirmed=days[20])
    result = evaluator("SELF", event)
    assert result["volume_ratio"] == 1.5
    assert result["momentum_pct"] == 10 * sign
    assert result["sector_edge_pp"] == 2.5 * sign
    assert result["passed"] == result["available"] == 3
    assert evaluator("SELF", event | {"state": "failed"}) is None
    assert evaluator("SELF", event | {"state": "detected"}) is None


def test_missing_volume_and_sector_are_not_negative_signals():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(21)]
    bars = [PriceBar(day, 100, 100, 100 + i) for i, day in enumerate(days)]
    evaluator = breakout_evaluator({"SELF": bars}, {"SELF": ""}, days)
    result = evaluator("SELF", dict(kind="Double bottom", state="confirmed", confirmed=days[-1]))
    assert result["volume_ratio"] is None
    assert result["sector_edge_pp"] is None
    assert result["passed"] == result["available"] == 1
