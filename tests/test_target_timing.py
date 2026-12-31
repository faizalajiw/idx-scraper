from datetime import date, timedelta

from idx_scraper.api.analytics.target_timing import estimate


def test_target_timing_uses_calendar_and_only_complete_pre_signal_windows():
    days = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(130)]
    row = {
        "day": days[120],
        "missing_sessions": ["2027-01-04", "2027-01-06"],
        "last_session": "2027-01-06",
        "target": "110",
        "stop": "90",
    }
    bars = {d: {"high": 111, "low": 99, "close": 100} for d in days}
    # A simultaneous hit on the first bar must count as a stop.
    bars[days[1]]["low"] = 89
    del bars[days[10]]
    result = estimate(row, days[-1], days, bars, [days[20]])
    assert result and result["samples"] == 118 - 3 - 2
    assert result["hits"] == result["samples"] - 1
    assert result["median"] == "2027-01-04"
    for bar in bars.values():
        bar["high"] = 105
    bars[days[119]]["high"] = 111
    sparse = estimate(row, days[-1], days, bars, [])
    assert sparse and sparse["hits"] == 1 and "median" not in sparse
    row["missing_sessions"] = [days[110], "2027-01-06"]
    assert estimate(row, days[-1], days, bars, []) is None
