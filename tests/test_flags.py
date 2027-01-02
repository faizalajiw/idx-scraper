from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.flags import flags, pole_patterns
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*tail, bear=False, volume=150):
    prices = [100, 104, 108, 112, 116, 120, 119, 118, 117, 116, 115, *tail]
    return [
        PriceBar(
            date(2026, 1, 1) + timedelta(days=i),
            p + 1,
            p - 1,
            p,
            p,
            200 if i <= 5 else 100 if i <= 10 else volume,
        )
        for i, v in enumerate(prices)
        for p in [200 - v if bear else v]
    ]


@pytest.mark.parametrize("bear", [False, True])
def test_breakout(bear):
    bars = sample(115, 117, 114, 111, 110, 112, 113, bear=bear)
    assert not flags(bars[:10])
    assert flags(bars[:11])[0]["kind"] == ("Bear flag" if bear else "Bull flag")
    assert flags(bars[:12])[0]["state"] == "detected"
    event = flags(bars[:13])[0]
    assert event["direction"] == ("down" if bear else "up")
    assert event["breakout_volume"] == 1.5
    assert flags(bars[:14])[0]["state"] == "retest"
    result = flags(bars)[0]
    assert result["state"] == "failed"
    assert result["returns"]["5"] == bars[17].close / bars[13].open
    assert "returns" not in flags(bars, latest=True)[0]


def test_rejections():
    assert flags(sample(116, volume=100))[0]["state"] == "invalid"
    assert flags(sample(112))[0]["state"] == "invalid"
    assert flags(sample(114, 113, 112, 111, 110))[0]["state"] == "expired"
    bars = sample()
    bars[10] = bars[10]._replace(volume=700)
    assert not flags(bars)
    bars[10] = bars[10]._replace(volume=None)
    assert not flags(bars)
    bars = sample()
    bars[0] = bars[0]._replace(close=115)
    assert not flags(bars)


def pennant(*tail, bear=False, volume=150, slope=0.4):
    bars = sample(*tail, bear=bear, volume=volume)
    mid = 85 if bear else 115
    for i in range(5):
        radius = 4 - i * slope
        bars[i + 6] = bars[i + 6]._replace(high=mid + radius, low=mid - radius, close=mid, open=mid)
    return bars


@pytest.mark.parametrize("bear", [False, True])
def test_pennant_history_and_retest(bear):
    bars = pennant(117, 118, 117, 115, 115, 116, 116, bear=bear)
    assert pole_patterns(bars[:10]) == ([], [])
    assert not pole_patterns(sample(bear=bear))[1]
    assert not flags(bars[:11])
    event = pole_patterns(bars[:11])[1][0]
    assert event["kind"] == ("Bearish pennant" if bear else "Bullish pennant")
    assert event["high"] - event["low"] == pytest.approx(4.8)
    assert pole_patterns(bars[:12])[1][0]["state"] == "detected"
    confirmed = pole_patterns(bars[:13])[1][0]
    assert confirmed["direction"] == ("down" if bear else "up")
    assert confirmed["breakout_volume"] == 1.5
    assert pole_patterns(bars[:14])[1][0]["state"] == "retest"
    final = pole_patterns(bars)[1][0]
    assert final["state"] == "failed"
    assert final["returns"]["5"] == bars[17].close / bars[13].open
    recent = pole_patterns(bars, latest=True)[1][0]
    assert all(final[key] == value for key, value in recent.items())


def test_pennant_volume_direction_and_apex():
    assert pole_patterns(pennant(118, volume=100))[1][0]["state"] == "invalid"
    assert pole_patterns(pennant(112))[1][0]["state"] == "invalid"
    assert pole_patterns(pennant(115, 115, 120, slope=0.6))[1][0]["state"] == "expired"
    assert pole_patterns(pennant(*([115] * 5), 120))[1][0]["state"] == "expired"
    assert not pole_patterns(pennant(slope=0.8))[1]
