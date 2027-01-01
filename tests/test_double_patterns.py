from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.double_patterns import doubles, regimes
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*closes):
    bars = [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), 104, 102, 103, 103, 100, 5000)
        for i in range(40)
    ]
    for i in (30, 37):
        bars[i] = bars[i]._replace(low=100)
    bars[33] = bars[33]._replace(high=106)
    for c in closes:
        bars.append(PriceBar(bars[-1].day + timedelta(days=1), c + 1, c - 1, c, c, 100, 5000))
    return bars


def test_two_right_bars_and_strict_close():
    bars = sample(106, 107, 106, 105)
    assert not doubles(bars[:38])
    assert doubles(bars[:39])[0]["state"] == "forming"
    assert doubles(bars[:41])[0]["state"] == "detected"
    assert doubles(bars[:42])[0]["state"] == "confirmed"
    assert doubles(bars[:43])[0]["state"] == "retest"
    assert doubles(bars)[0]["state"] == "failed"
    assert doubles(bars)[0]["detected"] == bars[39].day


def test_invalidation_expiry_and_top():
    assert doubles(sample(99, 109))[0]["state"] == "invalid"
    assert doubles(sample(*[103] * 10))[0]["state"] == "expired"
    bars = [
        b._replace(high=210 - b.low, low=210 - b.high, close=210 - b.close) for b in sample(108)
    ]
    top = doubles(bars)[0]
    assert top["kind"] == "Double top"
    assert top["state"] == "confirmed"
    assert top["boundary"] == 110


def test_entry_next_open_and_censoring():
    bars = sample(107, 108, 109, 110, 111, 112)
    market = regimes([dict(date=b.day, price=i) for i, b in enumerate(bars)])
    d = doubles(bars, index=market)[0]
    assert d["returns"] == {"5": pytest.approx(112 / 108)}
    assert d["market"] == "up"
    assert d["median_value"] == 5000
    assert "returns" not in doubles(bars, latest=True)[0]
    bars[41] = bars[41]._replace(open=None)
    assert doubles(bars)[0]["returns"] == {}
