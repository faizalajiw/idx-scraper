import json
from datetime import datetime

from idx_scraper.jobs.daily_report import write_daily_report


def test_daily_report_revises_partial_session_and_compares_prior_exchange_day(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("IDX_HOLIDAYS", "2026-12-25")
    monday = datetime.fromisoformat("2026-12-28T21:35:00+07:00")
    assert write_daily_report(datetime.fromisoformat("2026-12-25T21:35:00+07:00"), tmp_path) is None
    report = write_daily_report(monday, tmp_path)
    assert "Snapshot Confluence belum tersedia." in report.read_text(encoding="utf-8")

    confluence = tmp_path / "confluence"
    confluence.mkdir()
    for session, code in (("2026-12-24", "BBRI"), ("2026-12-28", "BBCA")):
        (confluence / f"snapshot-{session}.json").write_text(
            json.dumps(
                {
                    "day": session,
                    "price_count": 946,
                    "fundamentals": "2026-11-30",
                    "rows": [
                        {
                            "code": code,
                            "score": 70,
                            "baseline": True,
                            "close": 6000,
                            "support": True,
                            "rsi": 29.0,
                            "foreign_positive": True,
                            "volume": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    momentum = tmp_path / "momentum"
    momentum.mkdir()
    (momentum / "snapshot-2026-12-28.json").write_text(
        json.dumps(
            {
                "day": "2026-12-28",
                "ihsg": 5173.861,
                "ma50": 5294.2,
                "active": False,
                "eligible": 199,
                "rows": [{"code": "BBCA", "score": 5, "return_60": 0.3}],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "2026-12-28.csv").write_text(
        "session,ticker,horizon_sessions,p10_original,p10_calibrated\n"
        "2026-12-28,BBCA,5,5600,5500\n"
        "2026-12-24,BBRI,5,3000,2900\n",
        encoding="utf-8",
    )
    assert write_daily_report(monday.replace(hour=22), tmp_path) == report
    content = report.read_text(encoding="utf-8")
    assert "masuk **BBCA** · keluar **BBRI**" in content
    assert "Filter IHSG > MA50 **Nonaktif**" in content
    assert "1 saham dengan proyeksi P10." in content
    assert "| BBCA | 5,600.00 | 5,500.00 |" in content
    assert list(report.parent.iterdir()) == [report]
