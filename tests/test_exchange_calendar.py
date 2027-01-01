from datetime import date
from unittest.mock import Mock

import pytest

from idx_scraper import exchange_calendar as cal
from idx_scraper.health import EXCHANGE_HOLIDAYS, parse_holidays


def record():
    return dict(
        year=2027,
        dates=sorted(d.isoformat() for d in EXCHANGE_HOLIDAYS if d.year == 2027),
        sessions=[19, 19, 15, 22, 16, 21, 22, 21, 22, 21, 22, 21],
        total=241,
        source="idx",
    )


def test_verify_and_skip_duplicate():
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = (cal.validate(record()),)
    assert not cal.save(conn, record())
    conn.execute.return_value.fetchone.return_value = None
    assert cal.save(conn, record())


@pytest.mark.parametrize(
    "field,value",
    [
        ("year", 2028),
        ("total", 240),
        ("sessions", [20] * 12),
        ("dates", []),
        ("dates", ["2027-01-01"] * 20),
    ],
)
def test_invalid_never_writes(field, value):
    conn = Mock()
    with pytest.raises(ValueError):
        cal.save(conn, {**record(), field: value})
    conn.execute.assert_not_called()


def test_cached_calendar_survives_outage(monkeypatch):
    monkeypatch.setattr(cal, "_cache", {2027: [date(2027, 1, 4)]})
    monkeypatch.setattr(cal, "_refresh_at", 0)
    monkeypatch.setattr(cal.db, "tersedia", lambda: True)
    monkeypatch.setattr(cal.db, "connect", Mock(side_effect=cal.db.psycopg.OperationalError()))
    monkeypatch.setenv("IDX_HOLIDAYS", "2027-01-06")
    assert parse_holidays() == {date(2026, 12, 31), date(2027, 1, 4), date(2027, 1, 6)}
