from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.triples import triples
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*tail, bottom=False):
    prices = [
        90,
        93,
        96,
        99,
        102,
        106,
        110,
        107,
        103,
        100,
        104,
        108,
        111,
        107,
        104,
        101,
        104,
        107,
        110,
        107,
        103,
        *tail,
    ]
    bars = []
    for i, v in enumerate(prices):
        p = 200 - v if bottom else v
        bars.append(
            PriceBar(
                date(2026, 1, 1) + timedelta(days=i), p + 1, p - 1, p, p, 200 if i == 22 else 100
            )
        )
    return bars


@pytest.mark.parametrize("bottom", [False, True])
def test_triple_lifecycle(bottom):
    bars = sample(99, 97, 98, 101, 103, 104, 105, bottom=bottom)
    assert not triples(bars[:20])
    candidate = triples(bars[:21])[0]
    assert candidate["kind"] == ("Triple bottom" if bottom else "Triple top")
    assert candidate["trigger"] == (101 if bottom else 99)
    assert triples(bars[:22])[0]["state"] == "detected"
    event = triples(bars[:23])[0]
    assert event["direction"] == ("up" if bottom else "down")
    assert event["breakout_volume"] == 2
    assert event["points"] == candidate["points"]
    assert triples(bars[:24])[0]["state"] == "retest"
    result = triples(bars)[0]
    assert result["state"] == "failed"
    assert result["returns"]["5"] == bars[27].close / bars[23].open
    assert "returns" not in triples(bars, latest=True)[0]


def test_reject_double_and_head():
    bars = sample()
    assert not triples(bars[:17])
    bars[12] = bars[12]._replace(high=120)
    assert not triples(bars)


def test_expiration_invalidation_and_age():
    assert triples(sample(113))[0]["state"] == "invalid"
    assert triples(sample(*([103] * 10)))[0]["state"] == "expired"
    assert not triples(sample(*([103] * 21)), latest=True)
