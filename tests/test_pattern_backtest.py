from datetime import date, timedelta

from idx_scraper.api.analytics.pattern_backtest import exit_trade, simulate
from idx_scraper.api.analytics.value_screen import PriceBar


def candle(offset, high=101, low=99, opening=100, close=100):
    return PriceBar(date(2026, 1, 1) + timedelta(days=offset), high, low, close, opening, 100)


def test_stop_first_and_gap_fill():
    assert exit_trade([candle(1, high=111, low=94)], 5, 2)[1:] == (95, 1, "stop")
    assert exit_trade([candle(1), candle(2, high=92, low=89, opening=90, close=91)], 5, 2)[1:] == (
        90,
        2,
        "stop",
    )


def test_portfolio_compounds_and_skips_overlapping_and_incomplete_trades():
    prices = [candle(1), candle(2, high=111), candle(3), candle(4, low=94), candle(5)]
    confirm = candle(0).day
    result = simulate(
        {"AAA": prices, "BBB": prices},
        [("BBB", confirm), ("AAA", confirm), ("BBB", prices[1].day), ("AAA", prices[-1].day)],
        {b.day: 100 + i for i, b in enumerate(prices)},
        bars=2,
        stop=5,
        reward=2,
        cost=0.4,
        capital=1000,
    )
    assert [t["code"] for t in result["trades"]] == ["AAA", "BBB"]
    assert result["skipped"] == 1
    assert round(result["equity"], 3) == 1036.816
    assert round(result["drawdown"], 2) == 5.4
    assert round(result["ihsg"], 3) == 1019.902
    assert result["matched"] == 2
    partial = simulate(
        {"AAA": prices},
        [("AAA", confirm), ("AAA", prices[1].day)],
        {b.day: 100 + i for i, b in enumerate(prices[:2])},
        bars=2,
        stop=5,
        reward=2,
        cost=0.4,
        capital=1000,
    )
    assert partial["matched"] == 1
    assert partial["ihsg"] == 1010
    assert partial["matched_equity"] == 1096
