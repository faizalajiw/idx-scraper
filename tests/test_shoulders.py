from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.shoulders import shoulders
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*tail, inverse=False):
    prices = [
        92,
        94,
        96,
        98,
        100,
        104,
        110,
        107,
        103,
        100,
        105,
        112,
        120,
        115,
        107,
        102,
        105,
        108,
        111,
        109,
        107,
        *tail,
    ]
    if inverse:
        prices = [220 - p for p in prices]
    return [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), p + 1, p - 1, p, p)
        for i, p in enumerate(prices)
    ]


@pytest.mark.parametrize("inverse", [False, True])
def test_sloped_breakout(inverse):
    bars = sample(103, 102, 103, 105, 106, 107, 108, inverse=inverse)
    assert not shoulders(bars[:20])
    candidate = shoulders(bars[:21])[0]
    assert candidate["state"] == "detected"
    assert candidate["kind"] == ("Inverse head and shoulders" if inverse else "Head and shoulders")
    assert shoulders(bars[:22])[0]["state"] == "detected"
    event = shoulders(bars[:23])[0]
    assert event["direction"] == ("up" if inverse else "down")
    assert event["confirmed"] == bars[22].day
    assert event["points"] == candidate["points"]
    assert shoulders(bars[:24])[0]["state"] == "retest"
    assert shoulders(bars)[0]["state"] == "failed"
    assert shoulders(bars)[0]["returns"]["5"] == bars[27].close / bars[23].open
    assert "returns" not in shoulders(bars, latest=True)[0]


def test_invalid_expired_and_stale():
    assert shoulders(sample(122))[0]["state"] == "invalid"
    assert shoulders(sample(*([108] * 10)))[0]["state"] == "expired"
    assert not shoulders(sample(*([108] * 21)), latest=True)


def test_reject_equal_peaks():
    bars = sample()
    for i in (11, 12, 13):
        bars[i] = PriceBar(bars[i].day, 112, 110, 111)
    assert not shoulders(bars)


def test_keep_first_confirmed_right_shoulder():
    bars = sample(112, 110, 108)
    bars[21] = PriceBar(bars[21].day, 113, 105, 112)
    bars[22] = PriceBar(bars[22].day, 111, 104, 110)
    bars[23] = PriceBar(bars[23].day, 109, 103, 108)
    assert [e["detected"] for e in shoulders(bars)] == [bars[20].day]
