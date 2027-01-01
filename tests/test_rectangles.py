from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.rectangles import rectangles
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(*closes):
    bars = []
    for i in range(20):
        high = 110 if i in (5, 17) else 106
        low = 100 if i in (1, 11) else 104
        bars.append(PriceBar(date(2026, 1, 1) + timedelta(days=i), high, low, 105, 105, 100, 5000))
    for value in closes:
        bars.append(
            PriceBar(
                bars[-1].day + timedelta(days=1), value + 1, value - 1, value, value, 100, 5000
            )
        )
    return bars


@pytest.mark.parametrize("price,direction", [(111, "up"), (99, "down")])
def test_close_only_retest_and_return(price, direction):
    bars = sample(110, 100, price, price, 105)
    assert not rectangles(bars[:19])
    assert rectangles(bars[:22])[0]["state"] == "detected"
    event = rectangles(bars[:23])[0]
    assert event["direction"] == direction and event["state"] == "confirmed"
    assert event["high"] == 110 and event["low"] == 100
    assert event["confirmed"] == bars[22].day
    assert rectangles(bars[:24])[0]["state"] == "retest"
    assert rectangles(bars)[0]["state"] == "failed"


def test_no_alternation_or_ambiguous_bar():
    bars = sample()
    bars[17] = bars[17]._replace(low=100)
    assert not rectangles(bars)
    bars[17] = bars[17]._replace(low=104, high=130)
    assert not rectangles(bars)


def test_expiry_and_no_duplicate_windows():
    events = rectangles(sample(*[105] * 10, 111))
    assert len(events) == 1 and events[0]["state"] == "expired"
    assert "confirmed" not in events[0]
    assert rectangles(sample(*[105] * 9, 111))[0]["state"] == "confirmed"


def test_returns_start_next_open():
    bars = sample(111, 112, 113, 114, 115, 116)
    result = rectangles(bars, index={bars[20].day: "up"})[0]
    assert result["returns"] == {"5": pytest.approx(116 / 112)}
    assert result["market"] == "up"
    assert "returns" not in rectangles(bars, latest=True)[0]
    assert not rectangles(sample(*[105] * 21), latest=True)
