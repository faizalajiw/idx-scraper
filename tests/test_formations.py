from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.formations import double_shape, formations, reversals, six_swings
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(prices):
    return [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), v + 1, v - 1, v, v, 100 - i)
        for i, v in enumerate(prices)
    ]


def turns(values, top):
    return [(10 + 4 * i, top if i % 2 == 0 else not top, v) for i, v in enumerate(values)]


@pytest.mark.parametrize("top", [False, True])
@pytest.mark.parametrize(
    ("name", "ab", "bc", "ad"),
    [
        ("Gartley", 0.618, 0.5, 0.786),
        ("Bat", 0.45, 0.75, 0.886),
        ("Butterfly", 0.786, 0.6, 1.27),
        ("Crab", 0.6, 0.8, 1.618),
        ("Shark", 0.5, 1.3, 1.05),
        ("Quasimodo", 1.2, 1.3, 1.0),
    ],
)
def test_reversal(top, name, ab, bc, ad):
    b = 200 - 100 * ab
    prices = [100, 200, b, b + 100 * ab * bc, 200 - 100 * ad]
    if top:
        prices = [300 - v for v in prices]
    bars = sample([prices[-1]] * 30)
    (event,) = reversals(bars, turns(prices, top))
    assert event[0] == ("Bearish " if top else "Bullish ") + name
    if name != "Quasimodo":
        assert event[4]["ratios"][:2] == pytest.approx([ab, bc])
    assert not list(reversals(bars, turns([100, 200, 160, 170, 160], top)))


@pytest.mark.parametrize("top", [True, False])
@pytest.mark.parametrize("first", [True, False])
def test_shapes(top, first):
    prices = [110] * 22
    prices[10] = prices[18] = 101
    k = 10 if first else 18
    prices[k - 1] = prices[k + 1] = 102
    points = [100, 110, 100]
    if top:
        prices = [200 - v for v in prices]
        points = [200 - v for v in points]
    (event,) = double_shape(sample(prices), turns(points, top))
    assert event[0] == ("Eve and Adam" if first else "Adam and Eve") + (
        " top" if top else " bottom"
    )


@pytest.mark.parametrize(("prior", "name"), [(90, "Diamond top"), (130, "Diamond bottom")])
def test_diamond(prior, name):
    (event,) = six_swings(sample([prior] * 33), turns([115, 105, 120, 100, 114, 106], True))
    assert event[0] == name
    assert not list(six_swings(sample([prior] * 33), turns([115, 105, 120, 100, 125, 95], True)))


def test_contraction_requires_volume():
    points = turns([120, 100, 121, 108, 122, 115], True)
    bars = sample([90] * 33)
    (event,) = six_swings(bars, points)
    assert event[0] == "VCP"
    assert not list(six_swings(bars[::-1], points))


@pytest.mark.parametrize(
    ("tail", "state"), [([115], "confirmed"), ([99], "invalid"), ([108] * 10, "expired")]
)
def test_box_waits_for_floor(tail, state):
    prices = [100] * 19 + [110, 106, 107, 108, 109]
    assert not formations(sample(prices[:-1]))
    (box,) = formations(sample(prices))
    assert box["state"] == "detected"
    assert (box["trigger"], box["boundary"]) == (111, 105)
    (result,) = formations(sample(prices + tail))
    assert result["state"] == state
    assert result["detected"] == box["detected"]
