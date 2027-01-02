from datetime import date

from idx_scraper.api.analytics.value_screen import performance


def test_net_outcomes_include_failures_and_require_complete_horizon():
    day = date(2026, 10, 2)

    def event(ratio, **extra):
        return dict(kind="VCP", returns={"5": ratio}, **extra)

    a = [
        event(1.004, confirmed=day),
        event(0.98, confirmed=day, state="failed"),
        event(2),
        event(3, confirmed=date(2026, 10, 1)),
    ]
    b = [dict(kind="VCP", confirmed=day, returns={"5": 1.05, "10": 1.01})]
    rows = performance([("A", {"formations": a}), ("B", {"formations": b})], day)
    five, ten = rows
    assert five["n"] == 3 and five["wins"] == 1 and five["stocks"] == 2
    assert round(five["mean"], 3) == 0.733
    assert ten == dict(kind="VCP", bars=10, n=1, wins=1, stocks=1, mean=0.6)
