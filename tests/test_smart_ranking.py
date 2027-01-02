from datetime import date, timedelta
from types import SimpleNamespace

from idx_scraper.api.analytics.smart_ranking import calibrate, rank_stocks
from idx_scraper.api.analytics.value_screen import PriceBar


def sample():
    return [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), 102 + i, 99 + i, 100 + i, 100 + i, 100)
        for i in range(105)
    ]


def test_calibrate_failed_breakouts_and_purge_overlap():
    bars = sample()

    def event(i):
        return dict(kind="Double bottom", confirmed=bars[i].day, state="failed")

    signals = {"AAA": {"doubles": [event(54), event(55), event(61), event(103), event(61)]}}
    rows = calibrate({"AAA": bars}, signals, bars[-1].day)
    assert [(r["test"], r["n"]) for r in rows if r["bars"] == 5] == [(False, 1), (True, 1)]
    assert all(r["bucket"] == 60 and r["wins"] == 1 for r in rows)
    assert all(r["test"] for r in rows if r["bars"] > 5)


def test_ranking_uses_prior_resistance_and_eligible_candidates():
    bars = sample()
    stock = SimpleNamespace(
        code="AAA",
        sector="S",
        name="A",
        flow="akumulasi",
        net=500,
        discount=20,
        roe_pct=5,
        ratio_type="PER",
        confluence_scores={"Double bottom": 70},
        doubles=[dict(kind="Double bottom", state="detected")],
        shoulders=[],
        triples=[],
        roundings=[],
        formations=[],
        wedges=[],
    )
    rows = rank_stocks([stock], {"AAA": bars})
    assert len(rows) == 6
    assert next(r for r in rows if r["category"] == "breakout")["detail"] == 205
