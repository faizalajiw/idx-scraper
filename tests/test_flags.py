from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.flags import flags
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
