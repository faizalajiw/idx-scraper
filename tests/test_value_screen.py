from datetime import date, timedelta

import pytest

from idx_scraper.api.analytics.value_screen import (
    PriceBar,
    _median_value_20,
    _zone,
    fibonacci_pullback,
)
from idx_scraper.fundamentals import parse_snapshot


def _upswing() -> list[PriceBar]:
    start = date(2026, 11, 1)
    closes = [
        12,
        11,
        10,
        8,
        9,
        10,
        13,
        17,
        20,
        17,
        16,
        15,
        13,
        14,
        15,
        18,
        22,
        25,
        28,
        25,
        22,
        20,
        18,
    ]
    return [
        PriceBar(start + timedelta(days=i), close + 1, close - 1, close)
        for i, close in enumerate(closes)
    ]


def test_fibonacci_uses_confirmed_higher_high_and_higher_low() -> None:
    bars = _upswing()
    result = fibonacci_pullback(bars)
    assert result is not None
    assert result.swing_low_date == bars[12].day
    assert result.swing_high_date == bars[18].day
    assert result.fib_low == pytest.approx(15.638)
    assert result.fib_high == pytest.approx(18.494)


def test_liquidity_median_uses_exactly_the_latest_market_sessions() -> None:
    start = date(2026, 11, 1)
    bars = [
        PriceBar(start + timedelta(days=i), 11, 9, 10, value=float(i + 1) * 1e8)
        for i in range(24)
    ]
    sessions = [bar.day for bar in bars[-20:]]
    assert _median_value_20(bars, sessions) == 1.45e9
    assert _median_value_20(bars[:-1], sessions) is None
    assert _median_value_20(bars[:13] + bars[14:], sessions) is None
    for unknown in (None, 0, float("nan"), float("inf")):
        assert _median_value_20([*bars[:-1], bars[-1]._replace(value=unknown)], sessions) is None


@pytest.mark.parametrize("price,position", [(15, "below"), (18, "inside"), (21, "above")])
def test_research_zone_uses_the_same_boundaries(price, position) -> None:
    bars = _upswing()
    bars[-1] = PriceBar(bars[-1].day, price + 1, price - 1, price)
    zone = _zone(bars, 90, "61.8-78.6")
    assert zone["position"] == position
    assert zone["levels"]["0"] == 29
    assert zone["levels"]["100"] == 12
    assert zone["distance"] == pytest.approx(
        min(abs(price - 15.638), abs(price - 18.494)) * 100 / price
    )
    assert zone["retracement"] == pytest.approx((29 - price) * 100 / 17)
    assert (fibonacci_pullback(bars) is not None) == (position == "inside")


def test_band_selection_preserves_swing_and_rejects_short_history() -> None:
    bars = _upswing()
    zone = _zone(bars, 60, "38.2-50")
    assert zone["position"] == "below"
    assert zone["fib_low"] == zone["levels"]["50"]
    assert zone["fib_high"] == zone["levels"]["38.2"]
    assert not _zone(bars[:19], 90, "61.8-78.6")


@pytest.mark.parametrize("low,high,close", [(11, 20, 18), (17, 30, 18), (18, 22, 20)])
def test_fibonacci_rejects_broken_swing_or_price_outside_zone(low, high, close) -> None:
    bars = _upswing()
    bars[-1] = PriceBar(bars[-1].day, high, low, close)
    assert fibonacci_pullback(bars) is None


def test_monthly_source_keeps_report_date_and_bank_classification() -> None:
    payload = {
        "meta": {"totalItems": 1},
        "data": [
            {
                "code": "BBCA",
                "sector": "Financials",
                "industry": "Banks",
                "subSectorCode": "G1",
                "fsDate": "2026-09-30",
                "eps": 470,
                "bookValue": 2200,
                "roe": 20.92,
            }
        ],
    }
    (row,) = parse_snapshot(payload, date(2026, 11, 30))
    assert row.is_bank is True
    assert row.report_date == date(2026, 9, 30)
    assert (row.eps_ttm, row.book_per_share, row.roe_pct) == (470, 2200, 20.92)


def test_monthly_source_rejects_a_partial_snapshot() -> None:
    payload = {"meta": {"totalItems": 2}, "data": [{"code": "BBCA"}]}
    with pytest.raises(ValueError, match="tidak lengkap"):
        parse_snapshot(payload, date(2026, 11, 30))
