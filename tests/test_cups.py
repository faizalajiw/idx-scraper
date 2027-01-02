from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.cups import cups
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*tail, inverse=False, volume=200, sharp=False):
    prices = (
        [94, 97]
        + [80 + 20 * (abs(i - 10) / 10) ** (1 if sharp else 2) for i in range(21)]
        + [97, 95, 98, *tail]
    )
    bars = []
    for i, price in enumerate(prices):
        p = 200 - price if inverse else price
        bars.append(
            PriceBar(
                date(2026, 1, 1) + timedelta(days=i), p + 1, p - 1, p, p, 100 if i < 26 else volume
            )
        )
    return bars


@pytest.mark.parametrize("inverse", [False, True])
def test_cup_lifecycle(inverse):
    bars = sample(101, 103, 102, 99, 98, 99, 100, inverse=inverse)
    assert not cups(bars[:25])
    candidate = cups(bars[:26])[0]
    assert candidate["kind"] == ("Inverted cup and handle" if inverse else "Cup and handle")
    assert cups(bars[:27])[0]["state"] == "detected"
    confirmed = cups(bars[:28])[0]
    assert confirmed["direction"] == ("down" if inverse else "up")
    assert confirmed["points"] == candidate["points"]
    assert cups(bars[:29])[0]["state"] == "retest"
    final = cups(bars)[0]
    assert final["state"] == "failed"
    assert final["returns"]["5"] == bars[32].close / bars[28].open
    assert "returns" not in cups(bars, latest=True)[0]


def test_reject_v_deep_handle_and_low_volume():
    assert not cups(sample(sharp=True))
    split = sample()
    split[12] = split[12]._replace(low=95, high=97, close=96)
    assert not cups(split)
    bars = sample()
    bars[24] = bars[24]._replace(low=85)
    assert not cups(bars)
    assert cups(sample(103, volume=100))[0]["state"] == "invalid"
    assert cups(sample(88))[0]["state"] == "invalid"
    assert cups(sample(*([97] * 10)))[0]["state"] == "expired"
