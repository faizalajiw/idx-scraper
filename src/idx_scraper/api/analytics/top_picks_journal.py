"""Combine archived cohorts and the latest published Top Picks trial."""

import json
from pathlib import Path


def load_journal(state_dir: Path) -> dict:
    snapshots = sorted((state_dir / "top-picks-journal").glob("????-??-??.json"))
    snapshots.append(state_dir / "top-picks-trial.json")
    cohorts: dict[str, dict] = {}
    for path in snapshots:
        try:
            snapshot = json.loads(path.read_bytes())
        except FileNotFoundError:
            continue
        sessions = snapshot["market_sessions"]
        by_date: dict[str, list[dict]] = {}
        for row in snapshot["rows"]:
            by_date.setdefault(row["day"], []).append(row)
        for day, rows in by_date.items():
            cohorts[day] = {"day": day, "through": max(sessions, default=None), "rows": rows}
    return {"cohorts": [cohorts[day] for day in sorted(cohorts, reverse=True)]}
