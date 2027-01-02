from datetime import date, timedelta

from idx_scraper.api.analytics.value_screen import PriceBar, strength_periods


def test_strength_uses_same_sessions_and_exact_index_endpoints():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(61)]
    bars = [PriceBar(d, 200, 90, 100 + i) for i, d in enumerate(days)]
    data = {"FULL": bars, "GAP": bars[:58] + bars[59:], "IPO": bars[-6:]}
    periods = strength_periods(data, {days[0]: 1000, days[-1]: 1100}, days[-1])
    assert [p["span"] for p in periods] == [5, 10, 20, 60]
    assert set(periods[0]["returns"]) == {"FULL", "IPO"}
    assert periods[0]["ihsg"] is None
    assert periods[-1]["returns"] == {"FULL": 60}
    assert periods[-1]["ihsg"] == 10
    assert strength_periods({}, {}, days[-1]) == []
