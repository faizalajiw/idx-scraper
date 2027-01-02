from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from idx_scraper.api.analytics.sector_rotation import sector_rotation
from idx_scraper.api.analytics.value_screen import PriceBar


def test_same_members_dates_and_flow_coverage():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(11)]
    stocks = [SimpleNamespace(code=c, sector="Energy" if c in "AB" else "Bank") for c in "ABCD"]
    histories = {
        s.code: [
            PriceBar(d, 130, 90, 100 if i < 5 else 110 if i < 10 else 121, 100, 1, 1, i)
            for i, d in enumerate(days)
        ]
        for s in stocks
    }
    histories["B"][1] = histories["B"][1]._replace(net=None)
    histories["C"] = [b._replace(close=100) for b in histories["C"]]
    histories["D"].pop(3)
    (period,) = sector_rotation(stocks, histories, days)
    assert period["count"] == 3
    assert period["current"] == pytest.approx(20 / 3)
    bank, energy = period["rows"]
    assert bank["current"] == 0
    assert energy["previous"] == energy["current"] == 10
    assert energy["flow_count"] == 1
    assert (energy["previous_flow"], energy["flow"]) == (15, 40)
    assert sector_rotation(stocks, {}, days) == []
