import json
import runpy
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from idx_scraper.api.routes import riset


def test_journal_retains_previous_cohorts_and_prefers_live_status(tmp_path, monkeypatch):
    archive = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "deploy/sea-one/archive-top-picks.py")
    )["archive"]
    live = tmp_path / "top-picks-trial.json"
    old = {"day": "2026-12-23", "code": "ASSA", "buffer": "0.250", "status": "outside_entry"}
    updated = {"day": "2026-12-28", "code": "BNGA", "buffer": "0.375", "status": "target"}
    live.write_text(json.dumps({"market_sessions": ["2026-12-30"], "rows": [old]}))
    archive(live, tmp_path)
    live.write_text(json.dumps({"market_sessions": ["2027-01-04"], "rows": [updated]}))
    monkeypatch.setattr(riset, "STATE_DIR", tmp_path)
    app = FastAPI()
    path = "/api/screener/top-picks-journal"
    riset.route.register(app, paths={path})
    with TestClient(app) as client:
        result = client.get(path)
        assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
        cohorts = result.json()["cohorts"]
        assert [item["day"] for item in cohorts] == [updated["day"], old["day"]]
        assert cohorts[0]["rows"] == [updated]
        assert cohorts[1]["rows"] == [old]
        archive(live, tmp_path)
        changed = {**updated, "status": "stop"}
        live.write_text(json.dumps({"market_sessions": ["2027-01-05"], "rows": [changed]}))
        assert client.get(path).json()["cohorts"][0] == {
            "day": changed["day"],
            "through": "2027-01-05",
            "rows": [changed],
        }
        live.unlink()
        assert client.get(path).json()["cohorts"][0]["rows"] == [updated]
