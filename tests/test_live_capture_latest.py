from datetime import datetime
from types import SimpleNamespace

from idx_scraper import live_capture


class _Cursor:
    def __init__(self, calls):
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

    def executemany(self, sql, seq):
        self.calls.append((sql, list(seq)))

    def fetchall(self):
        return [{"code": "BBCA"}]


class _Conn:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return _Cursor(self.calls)

    def execute(self, sql, params=None):
        self.calls.append((sql, params))


def test_sweep_writes_latest_quote_per_code(monkeypatch):
    conn = _Conn()
    monkeypatch.setattr(live_capture.db, "connect", lambda **_: conn)
    quote = SimpleNamespace(close=100.0, previous=80.0, volume=5.0, value=500.0)
    client = SimpleNamespace(
        fetch_trading_daily=lambda code: quote, session=SimpleNamespace(last_status=200)
    )
    capture = live_capture.LiveCapture(client=client, delay_sec=0)
    capture._pause = lambda _: None

    assert capture.sweep_once() == 1
    sqls = [sql for sql, _ in conn.calls]
    assert any("research.intraday_ticks" in sql for sql in sqls)
    assert any("research.intraday_latest" in sql for sql in sqls)

    latest = next(params for sql, params in conn.calls if "into research.intraday_latest" in sql)
    code, session, captured_at, price, percent, volume, value = latest[0]
    assert code == "BBCA"
    assert session == datetime.now(live_capture.WIB).date()
    assert captured_at.tzinfo is not None
    assert (price, percent, volume, value) == (100.0, 25.0, 5.0, 500.0)
