"""Write an immutable local comparison of five-session P10 forecasts."""

import csv
import os
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from idx_scraper.api.analytics.chart_tools import projection
from idx_scraper.api.analytics.value_screen import _load_prices
from idx_scraper.api.database import get_cursor

HORIZON = 5
PRICE_HISTORY = timedelta(days=850)
MIN_TURNOVER = 1_000_000_000
CALIBRATION_THROUGH = "2026-07-02"
CALIBRATION_FACTOR = 0.9724084613067411
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "cone-p10"
FIELDS = (
    "session",
    "recorded_at_utc",
    "ticker",
    "horizon_sessions",
    "median_turnover_20_idr",
    "close",
    "p10_original",
    "p10_calibrated",
    "p50",
    "p90",
    "calibration_factor",
    "calibration_through",
)


def write_snapshot(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        with temp.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.link(temp, path)


def main():
    with get_cursor() as cur, cur.connection.transaction():
        cur.execute("set transaction isolation level repeatable read, read only")
        cur.execute("select max(trade_date) as session from research.prices_pit")
        session = cur.fetchone()["session"]
        if session is None or session.isoformat() <= CALIBRATION_THROUGH:
            raise SystemExit("No price session after the calibration cutoff.")
        path = OUTPUT / f"{session}.csv"
        if path.exists():
            print(f"Snapshot already recorded: {path}")
            return

        cur.execute(
            "select distinct code from research.prices_pit where trade_date = %s", (session,)
        )
        codes = [row["code"] for row in cur.fetchall()]
        cur.execute(
            """select code, ex_date, ratio from research.corporate_actions
               where code = any(%s) and ex_date between %s and %s
               and action_type in ('split','reverse_split','bonus','rights')""",
            (codes, session - PRICE_HISTORY, session),
        )
        actions = defaultdict(list)
        invalid = set()
        for row in cur.fetchall():
            ratio = float(row["ratio"] or 0)
            if isfinite(ratio) and ratio > 0:
                actions[row["code"]].append((row["ex_date"], ratio))
            else:
                invalid.add(row["code"])
        histories = _load_prices(
            cur, session, [code for code in codes if code not in invalid], actions, PRICE_HISTORY
        )

    recorded_at = datetime.now(UTC).isoformat(timespec="seconds")
    rows = []
    for ticker, bars in sorted(histories.items()):
        if bars[-1].day != session or len(bars) < 120 + HORIZON:
            continue
        turnover = median(bar.value or 0 for bar in bars[-20:])
        if turnover < MIN_TURNOVER:
            continue
        result = projection([bar.close for bar in bars], HORIZON)
        original, center, upper = (band[-1] for band in result["bands"])
        rows.append(
            dict(
                session=session,
                recorded_at_utc=recorded_at,
                ticker=ticker,
                horizon_sessions=HORIZON,
                median_turnover_20_idr=turnover,
                close=result["base"],
                p10_original=original,
                p10_calibrated=min(center, original * CALIBRATION_FACTOR),
                p50=center,
                p90=upper,
                calibration_factor=CALIBRATION_FACTOR,
                calibration_through=CALIBRATION_THROUGH,
            )
        )
    if not rows:
        raise SystemExit(f"No eligible active stocks for {session}.")
    try:
        write_snapshot(path, rows)
    except FileExistsError:
        print(f"Snapshot already recorded: {path}")
    else:
        print(f"Recorded {len(rows)} forecasts: {path}")


if __name__ == "__main__":
    main()
