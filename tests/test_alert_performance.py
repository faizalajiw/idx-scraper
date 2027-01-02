from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from idx_scraper.api.analytics.alert_performance import event_samples, summarize
from idx_scraper.api.analytics.value_screen import PriceBar
from idx_scraper.api.app import app
from idx_scraper.api.routes import emiten
from idx_scraper.api.watchlist_identity import watchlist_owner


def test_direction_and_complete_session_windows():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(18)]
    sessions = dict(zip(days, range(len(days)), strict=True))
    bars = [PriceBar(day, 102 - i, 98 - i, 100 - i) for i, day in enumerate(days)]
    failed = dict(
        kind="Double top", detected=days[1], confirmed=days[3], state="failed", changed=days[4]
    )
    pending = dict(kind="Double bottom", detected=days[-1], state="detected", changed=days[-1])
    ambiguous = dict(
        kind="Rectangle",
        detected=days[1],
        state="confirmed",
        confirmed=days[4],
        changed=days[4],
        direction="down",
    )
    samples = list(
        event_samples(
            "TEST", bars, {"groups": [failed, failed, pending, ambiguous]}, sessions, days[0]
        )
    )
    assert len(samples) == 4
    breakout = next(s for s in samples if s["stage"] == "breakout" and s["kind"] == "Double top")
    assert breakout["metrics"]["5"] == pytest.approx([500 / 97, 700 / 97, -100 / 97])
    assert breakout["failed"] is True
    assert next(s for s in samples if s["kind"] == "Double bottom")["metrics"] == {}
    rows = summarize(samples)["rows"]
    result = next(r for r in rows if r["stage"] == "breakout" and r["kind"] == "Double top")
    assert result["false_pct"] == 100 and result["false_n"] == 1
    assert result["periods"]["10"]["win"] == 100
    gap = list(event_samples("TEST", bars[:5] + bars[6:], {"groups": [failed]}, sessions, days[0]))
    assert set(next(s for s in gap if s["stage"] == "breakout")["metrics"]) == {"1"}


def test_watchlist_performance_uses_only_authenticated_owners_codes(monkeypatch):
    sample = dict(
        code="ABCD",
        kind="Double top",
        day="2026-12-01",
        stage="breakout",
        side="down",
        metrics={},
        failed=None,
    )
    snapshot = dict(
        date="2026-12-30",
        start="2026-10-02",
        stocks=2,
        market=summarize([sample]),
        by_code={"ABCD": [sample]},
    )
    monkeypatch.setattr(emiten, "read_snapshot", lambda: snapshot)
    monkeypatch.setattr(
        emiten.personal_watchlist, "read", lambda owner: ["ABCD"] if owner == "alice" else []
    )
    try:
        with TestClient(app) as client:
            for owner, expected in (("alice", 1), ("bob", 0)):
                app.dependency_overrides[watchlist_owner] = lambda owner=owner: owner
                response = client.get("/api/watchlist/alert-performance")
                assert response.status_code == 200
                assert response.headers["cache-control"] == "private, no-store"
                data = response.json()
                assert len(data["watchlist"]["rows"]) == expected
                assert len(data["market"]["rows"]) == 1
    finally:
        app.dependency_overrides.pop(watchlist_owner, None)
