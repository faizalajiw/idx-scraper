from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.chart_tools import (
    activity,
    activity_history,
    close_scenario,
    detect,
    projection,
)
from idx_scraper.api.analytics.value_screen import PriceBar


def sample():
    return [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), 110, 90, 100, 99, 100, 1000, 80)
        for i in range(22)
    ]


def test_sweep_vs_failed_break():
    bars = sample()
    bars[-1] = bars[-1]._replace(low=85)
    assert "Sweep bawah" in [event["label"] for event in detect(bars)]
    bars[-1] = bars[-1]._replace(close=87)
    assert "Sweep bawah" not in [event["label"] for event in detect(bars)]
    bars[-2] = bars[-2]._replace(high=120, close=115)
    assert "Bull trap" in [event["label"] for event in detect(bars)]
    assert not detect(bars[:21])


def test_daily_activity_excludes_current_session_from_baseline():
    bars = sample()
    bars[-1] = bars[-1]._replace(volume=200, value=3000)
    signal = activity(bars)
    assert signal["value_ratio"] == 3
    assert signal["volume_ratio"] == 2
    assert signal["flow"] == "akumulasi"
    assert activity(bars[:3])["flow"] is None


def test_chart_activity_is_point_in_time():
    bars = sample()
    bars[-2] = bars[-2]._replace(value=2000, net=-35)
    bars[-1] = bars[-1]._replace(value=None, net=None)
    history = activity_history(bars)
    assert history[-2] == dict(date=bars[-2].day, net=-35, value_ratio=2, spike=True)
    assert history[19]["value_ratio"] is None
    assert history[-1]["net"] is None and not history[-1]["spike"]
    assert len(activity_history(bars * 6)) == 120


def test_close_scenario_requires_history_and_reuses_stop_rules():
    bars = sample()
    assert close_scenario(bars[:20]) is None
    assert close_scenario(bars) == dict(entry_ref=100, stop=90, target=120, rr=2)
    assert close_scenario([b._replace(low=50) for b in bars])["stop"] == 95


@pytest.mark.parametrize("horizon", [5, 10, 20, 60])
def test_projection_reproducible_and_ordered(horizon):
    prices = [100 + i % 12 for i in range(310)]
    result = projection(prices, horizon)
    assert result == projection(prices, horizon)
    lo, mid, hi = result["bands"]
    assert len(mid) == horizon
    assert all(0 < a <= b <= c for a, b, c in zip(lo, mid, hi, strict=True))
    assert result["hits"] <= result["tested"]
    assert projection(prices[:50], horizon) is None
