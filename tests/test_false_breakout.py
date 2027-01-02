from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.false_breakout import false_breakout_evaluator
from idx_scraper.api.analytics.value_screen import PriceBar


def _bars(days, closes, *, lows=None, highs=None, volumes=None):
    return [
        PriceBar(
            day=day,
            high=highs[i] if highs else close,
            low=lows[i] if lows else close,
            close=close,
            volume=volumes[i] if volumes else 100,
        )
        for i, (day, close) in enumerate(zip(days, closes, strict=True))
    ]


@pytest.mark.parametrize("side, sign", [("up", 1), ("down", -1)])
def test_detector_failed_breakout_reports_distance_weak_volume_and_reclaim(side, sign):
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(25)]
    closes = [
        100 + sign * (10 if i == 20 else (-2 if i == 22 else 4 if i == 24 else 0))
        for i in range(25)
    ]
    volumes = [80 if i == 20 else 100 for i in range(25)]
    bars = _bars(days, closes, volumes=volumes)
    evaluator = false_breakout_evaluator({"SELF": bars})
    event = dict(
        kind="Rectangle",
        state="failed",
        direction=side,
        confirmed=days[20],
        changed=days[22],
        high=100,
        low=100,
    )
    result = evaluator("SELF", event)
    assert result is not None
    assert result["status"] == "failed"
    assert result["date"] == days[22]
    assert result["sessions_after"] == 2
    assert result["distance_pct"] == -2.0
    assert result["reclaimed"] is True
    assert result["reasons"] == ["close_inside", "weak_volume"]


def test_late_failed_detects_sloped_triangle_close_inside_sessions_4_to_10():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(28)]
    # Upper trendline rises +1 per session from 100 at day 10 to 110 at day 20.
    # At day 25 (+5), projected upper line is 115, so close 113 is back inside.
    closes = [105] * 28
    closes[20] = 112
    for i in range(21, 25):
        closes[i] = 110 + (i - 20) + 1
    closes[25] = 113
    closes[26] = 114
    closes[27] = 114
    evaluator = false_breakout_evaluator({"SELF": _bars(days, closes)})
    event = dict(
        kind="Symmetrical triangle",
        state="retest",
        direction="up",
        start=days[10],
        end=days[20],
        confirmed=days[20],
        changed=days[22],
        start_high=100,
        start_low=90,
        high=110,
        low=105,
    )
    result = evaluator("SELF", event)
    assert result is not None
    assert result["status"] == "late_failed"
    assert result["date"] == days[25]
    assert result["sessions_after"] == 5
    assert result["level"] == 115.0
    assert result["close_price"] == 113.0
    assert result["reclaimed"] is False


def test_failure_after_session_10_is_outside_window():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(20)]
    closes = [105] * 20
    closes[16] = 95
    evaluator = false_breakout_evaluator({"SELF": _bars(days, closes)})
    event = dict(
        kind="Double bottom",
        state="confirmed",
        confirmed=days[5],
        changed=days[5],
        points=[(days[0], 90), (days[2], 100), (days[4], 90)],
    )
    assert evaluator("SELF", event) is None


def test_head_and_shoulders_sloped_neckline_failure():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(20)]
    # Neckline slopes down -1 per session: 100 at day 4, 96 at day 8, 94 at day 10, 90 at day 14.
    closes = [95] * 20
    closes[10] = 92
    closes[11] = 91
    closes[12] = 90
    closes[13] = 89
    closes[14] = 92  # Above projected neckline 90 -> bearish breakout failed.
    evaluator = false_breakout_evaluator({"SELF": _bars(days, closes)})
    event = dict(
        kind="Head and shoulders",
        state="confirmed",
        direction="down",
        confirmed=days[10],
        changed=days[10],
        neckline=94.0,
        points=[
            (days[2], 110),
            (days[4], 100),
            (days[6], 115),
            (days[8], 96),
            (days[9], 108),
        ],
    )
    result = evaluator("SELF", event)
    assert result is not None
    assert result["status"] == "late_failed"
    assert result["date"] == days[14]
    assert result["sessions_after"] == 4
    assert result["level"] == 90.0
    assert result["distance_pct"] == -2.22


def test_risk_requires_two_concrete_signals_and_stays_silent_when_strong():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(10)]
    closes = [102] * 10
    closes[8] = 100.5
    lows = [99.0 if i == 8 else c for i, c in enumerate(closes)]
    bars = _bars(days[:9], closes[:9], lows=lows[:9])
    evaluator = false_breakout_evaluator({"SELF": bars})
    event = dict(
        kind="Cup and handle",
        state="confirmed",
        confirmed=days[5],
        changed=days[5],
        rim=100.0,
    )
    weak = dict(volume_ratio=0.8, momentum_pct=-1.0, sector_edge_pp=0.5)
    risk = evaluator("SELF", event, weak)
    assert risk is not None
    assert risk["status"] == "risk"
    assert set(risk["reasons"]) >= {"weak_volume", "weak_momentum", "near_level", "wick_rejection"}

    strong = dict(volume_ratio=2.0, momentum_pct=5.0, sector_edge_pp=1.2)
    # Remove wick/near level on last bar -> strong breakout returns None.
    strong_bars = _bars(days[:9], [105] * 9)
    assert false_breakout_evaluator({"SELF": strong_bars})("SELF", event, strong) is None


def test_converging_lines_stop_after_apex():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(15)]
    # Start span=2 (day 0->2), upper drops 5/day, lower rises 5/day -> crosses after day 2!
    closes = [90] * 15
    evaluator = false_breakout_evaluator({"SELF": _bars(days, closes)})
    event = dict(
        kind="Symmetrical triangle",
        state="confirmed",
        direction="up",
        start=days[0],
        end=days[2],
        confirmed=days[2],
        changed=days[2],
        start_high=120,
        start_low=90,
        high=110,
        low=100,
    )
    assert evaluator("SELF", event) is None


def test_detected_and_invalid_states_ignored():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(10)]
    evaluator = false_breakout_evaluator({"SELF": _bars(days, [100] * 10)})
    base = dict(
        kind="Rectangle", high=100, low=95, direction="up", confirmed=days[2], changed=days[3]
    )
    assert evaluator("SELF", base | {"state": "detected"}) is None
    assert evaluator("SELF", base | {"state": "invalid"}) is None
