from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.triangles import (
    converging_patterns,
    line_patterns,
    trend_patterns,
    triangles,
)
from idx_scraper.api.analytics.value_screen import PriceBar


def sample(dh, dl, *closes):
    bars = []
    for i in range(23):
        high = 120 + dh * i - (0 if i in (2, 14) else 2)
        low = 100 + dl * i + (0 if i in (8, 20) else 2)
        bars.append(PriceBar(date(2026, 1, 1) + timedelta(days=i), high, low, (high + low) / 2))
    for c in closes:
        bars.append(PriceBar(bars[-1].day + timedelta(days=1), c + 1, c - 1, c, c, 100, 5000))
    return bars


@pytest.mark.parametrize(
    ("dh", "dl", "name"),
    [(0, 0.5, "Ascending"), (-0.5, 0, "Descending"), (-0.25, 0.25, "Symmetrical")],
)
@pytest.mark.parametrize(("price", "direction"), [(121, "up"), (99, "down")])
def test_both_breakout_directions(dh, dl, name, price, direction):
    bars = sample(dh, dl, price)
    assert not triangles(bars[:22])
    candidate = triangles(bars[:23])[0]
    assert candidate["state"] == "detected" and candidate["detected"] == bars[22].day
    event = triangles(bars)[0]
    assert event["kind"] == name + " triangle"
    assert event["direction"] == direction and event["state"] == "confirmed"
    assert event["points"] == candidate["points"]
    assert event["high"] == pytest.approx(120 + 23 * dh)
    assert event["low"] == pytest.approx(100 + 23 * dl)


def test_moving_edge_wick_retest_and_failed_breakout():
    bars = sample(-0.5, 0, 108.5, 109, 108, 106)
    assert triangles(bars[:24])[0]["state"] == "detected"
    assert triangles(bars[:25])[0]["state"] == "confirmed"
    assert triangles(bars[:26])[0]["state"] == "retest"
    assert triangles(bars)[0]["state"] == "failed"


def test_apex_and_timeout():
    event = triangles(sample(-0.4, 0.4, 110, 110, 121))[0]
    assert event["state"] == "expired" and "confirmed" not in event
    assert event["end"] < event["changed"]
    assert triangles(sample(-0.25, 0.25, *[110] * 10, 121))[0]["state"] == "expired"


def test_reject_parallel_wedge_and_broken_range():
    for dh, dl in [(0, 0), (0.2, 0.4), (-0.4, -0.2), (0.2, -0.2)]:
        assert not triangles(sample(dh, dl))
    bars = sample(0, 0.5)
    bars[-1] = bars[-1]._replace(high=122, close=121)
    assert not triangles(bars)


def test_forward_outcome_and_screener():
    bars = sample(0, 0.5, 122, 125, 126, 127, 128, 130)
    event = triangles(bars, index={bars[23].day: "up"})[0]
    assert event["returns"] == {"5": pytest.approx(130 / 125)}
    assert event["market"] == "up"
    assert "returns" not in triangles(bars, latest=True)[0]
    assert not triangles(sample(0, 0.5, *[122] * 21), latest=True)


@pytest.mark.parametrize(
    ("dh", "dl", "name"), [(0.2, 0.4, "Rising wedge"), (-0.4, -0.2, "Falling wedge")]
)
@pytest.mark.parametrize(("price", "direction"), [(128, "up"), (90, "down")])
def test_wedge_direction_volume_and_history(dh, dl, name, price, direction):
    bars = sample(dh, dl, price, *([price] * 5))
    bars[:23] = [b._replace(volume=50) for b in bars[:23]]
    assert converging_patterns(bars[:22]) == ([], [])
    candidate = converging_patterns(bars[:23])[1][0]
    assert candidate["state"] == "detected" and candidate["kind"] == name
    other, events = converging_patterns(bars)
    assert not other
    event = events[0]
    assert event["points"] == candidate["points"]
    assert event["direction"] == direction and event["breakout_volume"] == 2
    assert event["returns"]["5"] == 1
    recent = converging_patterns(bars, latest=True)[1][0]
    assert all(event[key] == val for key, val in recent.items())


def test_wedge_touch_retest_failure_and_expiration():
    bars = sample(0.2, 0.4, 124.6, 126, 125, 124)
    assert converging_patterns(bars[:24])[1][0]["state"] == "detected"
    assert converging_patterns(bars[:25])[1][0]["state"] == "confirmed"
    assert converging_patterns(bars[:26])[1][0]["state"] == "retest"
    assert converging_patterns(bars)[1][0]["state"] == "failed"
    assert converging_patterns(sample(0.2, 0.2))[1] == []
    assert converging_patterns(sample(-0.2, -0.4))[1] == []
    event = converging_patterns(sample(0.2, 0.4, *([120] * 10)))[1][0]
    assert event["state"] == "expired"


@pytest.mark.parametrize(
    ("slope", "kind"), [(0.25, "Ascending channel"), (-0.25, "Descending channel")]
)
@pytest.mark.parametrize(("price", "direction"), [(130, "up"), (90, "down")])
def test_channel_directions_and_history(slope, kind, price, direction):
    bars = sample(slope, slope, price, *([price] * 5))
    bars[:23] = [b._replace(volume=50) for b in bars[:23]]
    assert trend_patterns(bars[:22]) == ([], [], [])
    triangles_found, wedges, channels = trend_patterns(bars[:23])
    assert not triangles_found and not wedges
    candidate = channels[0]
    assert candidate["kind"] == kind and candidate["state"] == "detected"
    event = trend_patterns(bars)[2][0]
    assert event["direction"] == direction and event["breakout_volume"] == 2
    assert event["points"] == candidate["points"]
    assert event["high"] == pytest.approx(120 + 23 * slope)
    assert event["low"] == pytest.approx(100 + 23 * slope)
    assert event["returns"]["5"] == 1
    recent = trend_patterns(bars, latest=True)[2][0]
    assert all(event[key] == value for key, value in recent.items())


def test_parallel_fit_wick_retest_and_timeout():
    event = trend_patterns(sample(0.25, 0.27))[2][0]
    assert event["high"] - event["low"] == pytest.approx(event["start_high"] - event["start_low"])
    for dh, dl in [(0, 0), (0.2, 0.4), (-0.4, -0.2), (-0.2, 0.2), (0.4, 0.2)]:
        assert not trend_patterns(sample(dh, dl))[2]
    bars = sample(0.25, 0.25, 125.75, 128, 127, 125)
    assert trend_patterns(bars[:24])[2][0]["state"] == "detected"
    assert trend_patterns(bars[:25])[2][0]["state"] == "confirmed"
    assert trend_patterns(bars[:26])[2][0]["state"] == "retest"
    assert trend_patterns(bars)[2][0]["state"] == "failed"
    assert trend_patterns(sample(0.25, 0.25, *([114] * 10)))[2][0]["state"] == "expired"


@pytest.mark.parametrize(("price", "direction"), [(132, "up"), (90, "down")])
def test_megaphone_breakout(price, direction):
    bars = sample(0.25, -0.25, price, *([price] * 5))
    bars[:23] = [b._replace(volume=50) for b in bars[:23]]
    assert not line_patterns(bars[:22])[3]
    triangles_found, wedges, channels, events = line_patterns(bars[:23])
    assert not triangles_found and not wedges and not channels
    candidate = events[0]
    assert candidate["kind"] == "Broadening formation" and candidate["state"] == "detected"
    assert candidate["high"] - candidate["low"] > candidate["start_high"] - candidate["start_low"]
    event = line_patterns(bars)[3][0]
    assert event["direction"] == direction and event["breakout_volume"] == 2
    assert event["points"] == candidate["points"]
    assert event["returns"]["5"] == 1
    recent = line_patterns(bars, latest=True)[3][0]
    assert all(event[key] == value for key, value in recent.items())


def test_megaphone_retest_expiration_and_rejections():
    bars = sample(0.25, -0.25, 125.75, 128, 127, 125)
    assert line_patterns(bars[:24])[3][0]["state"] == "detected"
    assert line_patterns(bars[:25])[3][0]["state"] == "confirmed"
    assert line_patterns(bars[:26])[3][0]["state"] == "retest"
    assert line_patterns(bars)[3][0]["state"] == "failed"
    assert line_patterns(sample(0.25, -0.25, *([110] * 10)))[3][0]["state"] == "expired"
    for dh, dl in [(0, 0), (0.2, 0.4), (-0.2, 0.2), (0.25, 0.25), (0.25, 0), (0.05, -0.05)]:
        assert not line_patterns(sample(dh, dl))[3]
