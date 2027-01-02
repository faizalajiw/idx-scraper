from datetime import date, timedelta

from idx_scraper.api.analytics.pattern_lab import (
    aggregate,
    confluence,
    market_regimes,
    walk_forward,
)
from idx_scraper.api.analytics.value_screen import PriceBar


def test_confluence_reports_missing_evidence_and_unknown_direction():
    bars = [
        PriceBar(date(2026, 1, 1) + timedelta(days=i), 102 + i, 100 + i, 101 + i, 101 + i, 100)
        for i in range(55)
    ]
    result = confluence(dict(kind="VCP", state="confirmed"), bars, dict(volume_ratio=2))
    assert result["score"] == 85 and result["coverage"] == 85
    assert confluence(dict(kind="Rectangle", state="detected"), bars, {}) is None
    weekly = aggregate(bars, True)
    assert weekly[-1].day.isocalendar().week != bars[-1].day.isocalendar().week
    assert weekly[-1].volume == 700
    assert (
        list(market_regimes([dict(date=b.day, price=100) for b in bars]).values())
        == ["sideways"] * 35
    )


def test_walk_forward_purges_training_and_test_positions_across_cutoffs():
    samples = [(i, "A", 1, None) for i in range(100, 105)]
    samples += [(i, "B", 99, None) for i in range(111, 120)]
    samples += [(120, "A", 3, None), (150, "A", 90, None), (125, "B", 99, None)]
    (fold,) = walk_forward(samples, 160, train=120)
    assert fold["kind"] == "A"
    assert fold["n"] == 1 and fold["mean"] == 3
