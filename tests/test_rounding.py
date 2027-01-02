from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.rounding import roundings
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*tail, top=False, power=2, depth=20):
    prices = [100 - depth + depth * abs((i - 10) / 10) ** power for i in range(21)]
    bars = []
    for i, v in enumerate([*prices, *tail]):
        p = 200 - v if top else v
        bars.append(
            PriceBar(
                date(2026, 1, 1) + timedelta(days=i), p + 1, p - 1, p, p, 200 if i == 22 else 100
            )
        )
    return bars


@pytest.mark.parametrize("top", [False, True])
def test_rounding_lifecycle(top):
    bars = sample(100, 103, 101, 99, 98, 99, 100, top=top)
    assert not roundings(bars[:20])
    candidate = roundings(bars[:21])[0]
    assert candidate["kind"] == ("Rounding top" if top else "Rounding bottom")
    assert candidate["span"] == 20 and candidate["depth_pct"] == 20
    assert roundings(bars[:22])[0]["state"] == "detected"
    event = roundings(bars[:23])[0]
    assert event["direction"] == ("down" if top else "up")
    assert event["breakout_volume"] == 2
    assert event["points"] == candidate["points"]
    assert roundings(bars[:24])[0]["state"] == "retest"
    final = roundings(bars)[0]
    assert final["state"] == "failed"
    assert final["returns"]["5"] == bars[27].close / bars[23].open
    assert "returns" not in roundings(bars, latest=True)[0]


def test_reject_v_flat_shallow_and_partial_recovery():
    assert not roundings(sample(power=1))
    assert not roundings(sample(depth=0))
    assert not roundings(sample(depth=5))
    bars = sample()
    bars[-1] = bars[-1]._replace(close=94)
    assert not roundings(bars)


def test_invalid_expired_and_stale():
    assert roundings(sample(79))[0]["state"] == "invalid"
    assert roundings(sample(*([96] * 10)))[0]["state"] == "expired"
    assert not roundings(sample(*([96] * 21)), latest=True)


def test_intermediate_duration_and_no_duplicate():
    bars = []
    for i in range(28):
        price = 80 + 20 * (2 * i / 27 - 1) ** 2
        bars.append(PriceBar(date(2026, 1, 1) + timedelta(days=i), price + 1, price - 1, price))
    events = roundings(bars)
    assert len(events) == 1
    assert 20 < events[0]["span"] < 30
    assert roundings(bars, latest=True) == events
