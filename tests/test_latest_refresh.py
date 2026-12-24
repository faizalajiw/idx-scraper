import importlib.util
from datetime import UTC, date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from idx_scraper.client import IDXClient
from idx_scraper.intraday_latest import validate_payload


def payload():
    return {
        "data": [
            dict(
                StockCode=f"T{i}",
                Date="2026-12-28T00:00:00",
                Close=100,
                Previous=80,
                Volume=10,
                Value=1000,
            )
            for i in range(100)
        ]
    }


def test_complete_snapshot():
    rows = validate_payload(payload(), date(2026, 12, 28), {f"T{i}" for i in range(100)})
    assert len(rows) == 100
    assert rows[0][2] == 25


@pytest.mark.parametrize("kind", ["empty", "partial", "duplicate", "wrong_date", "nan"])
def test_invalid_snapshot_retains_previous_by_failing_before_write(kind):
    raw = payload()
    if kind == "empty":
        raw = None
    elif kind == "partial":
        raw["data"] = raw["data"][:90]
    elif kind == "duplicate":
        raw["data"][1]["StockCode"] = "T0"
    elif kind == "wrong_date":
        raw["data"][0]["Date"] = "2026-12-23T00:00:00"
    else:
        raw["data"][0]["Close"] = float("nan")
    with pytest.raises(ValueError):
        validate_payload(raw, date(2026, 12, 28), {f"T{i}" for i in range(100)})


def test_closing_uses_source_date(monkeypatch):
    client = IDXClient()
    monkeypatch.setattr(client, "_get_json", lambda _: {"data": [{"Date": "2026-12-23T00:00:00"}]})
    with pytest.raises(ValueError, match="source session"):
        client.fetch_stock_summary("20261228", require_source_date=True)


@pytest.fixture
def scheduler_module():
    spec = importlib.util.spec_from_file_location(
        "sea_one_eod", Path(__file__).parents[1] / "deploy/sea-one/deploy_eod.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_complete_closing_and_snapshot_skip_fetch(scheduler_module, monkeypatch, tmp_path):
    mod = scheduler_module
    day = date(2026, 12, 28)
    (tmp_path / f"{day}.csv").touch()
    monkeypatch.setattr(mod.snapshot_cone_p10, "OUTPUT", tmp_path)
    monkeypatch.setattr(mod, "stocks_complete", lambda _: True)
    monkeypatch.setattr(mod, "_eod_fresh_for", lambda _: (True, True))
    stocks, index, snapshot = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(mod, "_simpan_eod_hari", stocks)
    monkeypatch.setattr(mod, "backfill_index_eod_idx", index)
    monkeypatch.setattr(mod.snapshot_cone_p10, "main", snapshot)
    mod._close_day(day)
    stocks.assert_not_called()
    index.assert_not_called()
    snapshot.assert_not_called()


def test_missing_index_withholds_snapshot(scheduler_module, monkeypatch, tmp_path):
    mod = scheduler_module
    monkeypatch.setattr(mod.snapshot_cone_p10, "OUTPUT", tmp_path)
    monkeypatch.setattr(mod, "stocks_complete", lambda _: True)
    monkeypatch.setattr(mod, "_eod_fresh_for", lambda _: (True, False))
    monkeypatch.setattr(mod.db, "dsn", lambda: "unused")
    monkeypatch.setattr(mod, "backfill_index_eod_idx", MagicMock())
    monkeypatch.setattr(mod, "_clear_api_cache", MagicMock())
    snapshot = MagicMock()
    monkeypatch.setattr(mod.snapshot_cone_p10, "main", snapshot)
    with pytest.raises(RuntimeError, match="incomplete"):
        mod._close_day(date(2026, 12, 28))
    snapshot.assert_not_called()


def test_snapshot_failure_retries_only_snapshot(scheduler_module, monkeypatch, tmp_path):
    mod = scheduler_module
    day = date(2026, 12, 28)
    path = tmp_path / f"{day}.csv"
    monkeypatch.setattr(mod.snapshot_cone_p10, "OUTPUT", tmp_path)
    monkeypatch.setattr(mod, "stocks_complete", lambda _: True)
    monkeypatch.setattr(mod, "_eod_fresh_for", lambda _: (True, True))
    cur = MagicMock()
    cur.__enter__.return_value.fetchone.return_value = {"day": day}
    monkeypatch.setattr(mod, "get_cursor", lambda: cur)
    stocks, index = MagicMock(), MagicMock()
    monkeypatch.setattr(mod, "_simpan_eod_hari", stocks)
    monkeypatch.setattr(mod, "backfill_index_eod_idx", index)
    snapshot = MagicMock(side_effect=[RuntimeError("disk unavailable"), None])
    monkeypatch.setattr(mod.snapshot_cone_p10, "main", snapshot)
    with pytest.raises(RuntimeError, match="disk unavailable"):
        mod._close_day(day)
    snapshot.side_effect = lambda: path.touch()
    mod._close_day(day)
    mod._close_day(day)
    assert snapshot.call_count == 2
    stocks.assert_not_called()
    index.assert_not_called()


@pytest.mark.parametrize("quarantine", [False, True])
def test_identical_eod_payload_is_not_appended(monkeypatch, quarantine):
    from datetime import datetime

    from idx_scraper import market_segment
    from idx_scraper.cli import eod
    from idx_scraper.models import EodStockRow

    row = EodStockRow(
        code="BBCA",
        date="20261228",
        close=100,
        open=100,
        high=100,
        low=100,
        volume=1,
        captured_at=datetime.now(UTC),
    )
    connection, cursor = MagicMock(), MagicMock()
    connection.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.execute.return_value = cursor
    cursor.fetchone.side_effect = [None, ("invalid",), (1,)] if quarantine else [(1,)]
    monkeypatch.setattr(eod.db, "dsn", lambda: "unused")
    monkeypatch.setattr(eod.db, "connect", lambda **_: connection)
    monkeypatch.setattr(market_segment, "ensure_table", lambda _: None)
    eod._ingest_eod_research([row])
    statements = [call.args[0].lower() for call in cursor.execute.call_args_list]
    assert not any(
        "insert into research.raw_eod" in sql or "insert into research.quarantine_eod" in sql
        for sql in statements
    )
