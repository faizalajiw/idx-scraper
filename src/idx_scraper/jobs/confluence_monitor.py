"""Record and evaluate prospective Confluence signals from closing prices."""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from math import isfinite
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory

from idx_scraper.api.analytics.value_screen import _load_prices, fibonacci_pullback
from idx_scraper.api.database import get_cursor
from idx_scraper.api.simulation import _rsi
from idx_scraper.health import expected_trading_date, parse_holidays
from idx_scraper.timeutil import WIB

OUTPUT = Path("/app/data/cone-p10/confluence")
ACTIONS = ("split", "reverse_split", "bonus", "rights")
YEAR_END_HOLIDAYS = {date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 5)}


def exchange_day(day):
    holidays = parse_holidays() | YEAR_END_HOLIDAYS
    return expected_trading_date(datetime.combine(day, time(22), WIB), holidays) == day


def collect(cur, day, counts, now):
    prior = [n for d, n in counts.items() if day - timedelta(days=35) <= d < day]
    if not exchange_day(day):
        return {"status": "holiday"}
    if not prior or counts.get(day, 0) < 0.95 * median(prior):
        return {"status": "closing_incomplete", "rows_seen": counts.get(day, 0)}
    cur.execute(
        """
        select max(snapshot_date) as snapshot from research.idx_fundamentals
        where snapshot_date <= %s and imported_at <= %s
    """,
        (day, now),
    )
    snapshot = cur.fetchone()["snapshot"]
    if snapshot is None or (day - snapshot).days > 75:
        return {"status": "fundamentals_missing_or_stale"}
    cur.execute(
        """
        select p.code, p.close, f.sector, f.industry, f.is_bank, f.report_date,
               f.eps_ttm, f.book_per_share
        from research.latest_pit p join research.idx_fundamentals f using(code)
        where p.trade_date = %s and f.snapshot_date = %s and f.imported_at <= %s
          and p.close > 0 and p.volume > 0
    """,
        (day, snapshot, now),
    )
    stocks = cur.fetchall()
    cur.execute(
        """
        select code, ex_date, ratio from research.corporate_actions
        where ex_date between %s and %s and action_type = any(%s)
    """,
        (day - timedelta(days=180), day, list(ACTIONS)),
    )
    actions = defaultdict(list)
    changed, invalid = set(), set()
    for r in cur:
        code, ex, ratio = r["code"], r["ex_date"], float(r["ratio"] or 0)
        if ex > snapshot:
            changed.add(code)
        if not isfinite(ratio) or ratio <= 0:
            invalid.add(code)
        else:
            actions[code].append((ex, ratio))
    groups = defaultdict(list)
    for r in stocks:
        denom = float((r["book_per_share"] if r["is_bank"] else r["eps_ttm"]) or 0)
        report = r["report_date"]
        if (
            r["code"] not in changed
            and report
            and 0 <= (day - report).days <= 185
            and r["sector"]
            and r["industry"]
            and isfinite(denom)
            and denom > 0
        ):
            groups[r["sector"], r["industry"], r["is_bank"]].append(
                (r["code"], float(r["close"]) / denom)
            )
    cheap = set()
    for group in groups.values():
        if len(group) >= 3:
            midpoint = median(ratio for _, ratio in group)
            cheap.update(code for code, ratio in group if ratio < midpoint)
    histories = _load_prices(cur, day, sorted(cheap - invalid), actions)
    rows = []
    for code, bars in histories.items():
        if len(bars) < 90 or bars[-1].day != day:
            continue
        bar = bars[-1]
        fib = fibonacci_pullback(bars) is not None
        support = bar.close <= 1.03 * min(b.low for b in bars[-20:])
        rsi = _rsi([b.close for b in bars[-15:]])
        nets = [b.net for b in bars[-10:]]
        flow = None if any(n is None or not isfinite(n) for n in nets) else sum(nets) > 0
        volume = bar.close > bars[-2].close and bar.volume > mean(b.volume for b in bars[-21:-1])
        score = (
            20 + 20 * fib + 15 * sum((support, rsi is not None and rsi < 30, flow is True, volume))
        )
        if fib or score >= 70:
            rows.append(
                dict(
                    code=code,
                    score=score,
                    baseline=fib,
                    close=bar.close,
                    support=support,
                    rsi=rsi,
                    foreign_positive=flow,
                    volume=volume,
                    median_turnover=median(b.value or 0 for b in bars[-20:]),
                )
            )
    return dict(
        status="ready",
        price_count=counts[day],
        fundamentals=snapshot,
        captured_at=now.isoformat(),
        rows=sorted(rows, key=lambda r: (-r["score"], r["code"])),
    )


def evaluate(cur, day, codes, counts, today):
    dates = []
    current = day
    while current < today and len(dates) < 10:
        current += timedelta(days=1)
        if exchange_day(current):
            dates.append(current)
    if len(dates) < 10:
        return {"status": "waiting"}
    for d in dates:
        prior = [n for p, n in counts.items() if d - timedelta(days=35) <= p < d]
        if not prior or counts.get(d, 0) < 0.95 * median(prior):
            return dict(status="missing_session", session=d)
    cur.execute(
        """
        select code, trade_date, open, low, close from research.latest_pit
        where trade_date = any(%s) and code = any(%s) and volume > 0
          and high >= close and close >= low and low > 0
    """,
        (dates, codes),
    )
    prices = {(r["code"], r["trade_date"]): r for r in cur}
    cur.execute(
        """
        select distinct code from research.corporate_actions where code = any(%s)
          and ex_date > %s and ex_date <= %s and action_type = any(%s)
    """,
        (codes, day, dates[-1], list(ACTIONS)),
    )
    affected = {r["code"] for r in cur}
    results = {}
    for code in codes:
        bars = [prices.get((code, d)) for d in dates]
        if code in affected:
            results[code] = {"excluded": "corporate_action"}
        elif any(b is None for b in bars):
            results[code] = {"excluded": "missing_traded_session"}
        else:
            entry = float(bars[0]["open"] or 0)
            low = min(float(b["low"]) for b in bars)
            if not isfinite(entry) or entry <= 0:
                results[code] = {"excluded": "invalid_open"}
            else:
                results[code] = dict(
                    entry=entry,
                    exit=float(bars[-1]["close"]),
                    net=float(bars[-1]["close"]) * 0.9975 / (entry * 1.0015) - 1,
                    adverse=low / entry - 1,
                )
    return dict(status="matured", entry_date=dates[0], exit_date=dates[-1], results=results)


def read_study(now, request):
    day = date.fromisoformat(request["preview"]) if request["preview"] else now.date()
    earliest = min([day, *(date.fromisoformat(k) for k in request["pending"])])
    with get_cursor() as cur, cur.connection.transaction():
        cur.execute("set transaction isolation level repeatable read, read only")
        cur.execute(
            """
            select trade_date, count(distinct code) as n from research.prices_pit
            where trade_date between %s and %s group by 1
        """,
            (earliest - timedelta(days=35), now.date()),
        )
        counts = {r["trade_date"]: r["n"] for r in cur}
        signal = (
            collect(cur, day, counts, now)
            if request["preview"] or not request["recorded"]
            else {"status": "outside_capture_window"}
        )
        if request["recorded"] and not request["preview"]:
            signal = {"status": "already_recorded"}
        results = {
            key: evaluate(cur, date.fromisoformat(key), codes, counts, now.date())
            for key, codes in request["pending"].items()
        }
    return dict(day=day, signal=signal, outcomes=results)


def save_once(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        temp.write_text(json.dumps(data, default=str, allow_nan=False, indent=2), encoding="utf-8")
        try:
            os.link(temp, path)
        except FileExistsError:
            return


def compare(snapshot, outcome):
    metrics = {}
    for label, rows in (
        ("confluence", [r for r in snapshot["rows"] if r["score"] >= 70]),
        ("value_fibonacci", [r for r in snapshot["rows"] if r["baseline"]]),
    ):
        for minimum in (0, 1_000_000_000):
            sample = [
                outcome["results"][r["code"]] for r in rows if r["median_turnover"] >= minimum
            ]
            valid = [r for r in sample if "net" in r]
            metrics[f"{label}_{minimum}"] = dict(
                scored=len(valid),
                excluded=len(sample) - len(valid),
                mean_net=mean(r["net"] for r in valid) if valid else None,
                median_net=median(r["net"] for r in valid) if valid else None,
                fraction_positive=mean(r["net"] > 0 for r in valid) if valid else None,
                median_adverse=median(r["adverse"] for r in valid) if valid else None,
            )
    return metrics


def run(now=None, preview=None, preview_outcome=None, output=OUTPUT):
    now = now or datetime.now(WIB)
    day = now.date()
    if not preview and (not exchange_day(day) or not time(21, 20) <= now.time() < time(23, 55)):
        return {"day": day, "status": "outside_schedule"}
    snapshots = {}
    if not preview:
        for path in sorted(output.glob("snapshot-*.json")):
            key = path.stem.removeprefix("snapshot-")
            if not (output / f"outcome-{key}.json").exists():
                snapshots[key] = json.loads(path.read_text(encoding="utf-8"))
    pending = {key: [r["code"] for r in snap["rows"]] for key, snap in snapshots.items()}
    if preview_outcome:
        if not preview:
            raise ValueError("A historical outcome requires --preview")
        pending[preview_outcome] = ["BBCA", "ASII"]
    data = read_study(
        now,
        {
            "preview": preview,
            "pending": pending,
            "recorded": (output / f"snapshot-{day}.json").exists(),
        },
    )
    signal = data["signal"]
    if preview:
        return dict(
            day=data["day"],
            status=signal["status"],
            confluence=sum(r["score"] >= 70 for r in signal.get("rows", [])),
            baseline=sum(r["baseline"] for r in signal.get("rows", [])),
            outcomes=data["outcomes"],
        )
    if signal["status"] == "ready":
        save_once(output / f"snapshot-{day}.json", dict(day=day, **signal))
    matured = {}
    for key, result in data["outcomes"].items():
        if result["status"] == "matured":
            report = dict(signal_date=key, **result, summary=compare(snapshots[key], result))
            save_once(output / f"outcome-{key}.json", report)
            matured[key] = report["summary"]
    return dict(
        day=day,
        status=signal["status"],
        matured=matured,
        blocked={
            key: result
            for key, result in data["outcomes"].items()
            if result["status"] == "missing_session"
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview")
    parser.add_argument("--preview-outcome")
    args = parser.parse_args()
    sys.stdout.write(
        json.dumps(run(preview=args.preview, preview_outcome=args.preview_outcome), default=str)
        + "\n"
    )


if __name__ == "__main__":
    main()
