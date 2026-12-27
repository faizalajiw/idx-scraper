"""Capture and evaluate the closing momentum study."""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import pairwise
from math import ceil, isfinite, prod
from pathlib import Path
from statistics import mean, median, stdev

from idx_scraper.api.database import get_cursor
from idx_scraper.jobs.confluence_monitor import ACTIONS, exchange_day, save_once
from idx_scraper.timeutil import WIB

OUTPUT = Path("/app/data/cone-p10/momentum")
HORIZONS = (5, 10, 20)


def collect(cur, day):
    cur.execute(
        """select date, close::float8 as price from index_summary_daily
           where code = 'COMPOSITE' and date <= %s and close > 0
             and extract(isodow from date) <= 5
           order by date desc limit 50""",
        (day,),
    )
    index = cur.fetchall()
    if len(index) != 50 or index[0]["date"] != day or not all(isfinite(r["price"]) for r in index):
        raise RuntimeError(f"Incomplete IHSG history for {day}")
    cur.execute(
        """select trade_date from research.latest_pit
           where trade_date between %s and %s and extract(isodow from trade_date) <= 5
             and volume > 0 and high >= close and close >= low and low > 0
           group by trade_date having count(*) >= 100
           order by trade_date desc limit 121""",
        (day - timedelta(days=250), day),
    )
    days = [r["trade_date"] for r in reversed(cur.fetchall())]
    if len(days) != 121 or days[-1] != day:
        raise RuntimeError(f"Incomplete stock history for {day}")
    cur.execute(
        """select code, trade_date, close::float8 as price, value::float8 as turnover
           from research.latest_pit where trade_date = any(%s)
             and volume > 0 and high >= close and close >= low and low > 0
           order by code, trade_date""",
        (days,),
    )
    histories = defaultdict(list)
    for r in cur:
        histories[r["code"]].append(r)
    cur.execute(
        """select code, ex_date, ratio::float8 from research.corporate_actions
           where ex_date > %s and ex_date <= %s and action_type = any(%s)""",
        (days[0], day, list(ACTIONS)),
    )
    actions = defaultdict(list)
    for r in cur:
        actions[r["code"]].append((r["ex_date"], r["ratio"]))
    rows = []
    for code, history in histories.items():
        if len(history) != 121 or not all(isfinite(r["price"]) for r in history):
            continue
        values = [r["turnover"] for r in history[-20:]]
        if any(v is None or not isfinite(v) or v <= 0 for v in values):
            continue
        turnover = median(values)
        adjustments = actions[code]
        if turnover < 1_000_000_000 or any(
            ratio is None or not isfinite(ratio) or ratio <= 0 for _, ratio in adjustments
        ):
            continue
        prices = [
            r["price"] / prod(ratio for ex, ratio in adjustments if r["trade_date"] < ex)
            for r in history[-61:]
        ]
        volatility = stdev(b / a - 1 for a, b in pairwise(prices))
        if volatility > 0:
            gain = prices[-1] / prices[0] - 1
            rows.append(
                dict(
                    code=code,
                    score=gain / volatility,
                    return_60=gain,
                    volatility=volatility,
                    turnover_median_20=turnover,
                )
            )
    if len(rows) < 30:
        raise RuntimeError(f"Insufficient eligible stocks for {day}")
    ihsg = index[0]["price"]
    ma50 = mean(r["price"] for r in index)
    return dict(
        day=day,
        ihsg=ihsg,
        ma50=ma50,
        active=ihsg > ma50,
        eligible=len(rows),
        rows=sorted(rows, key=lambda r: (-r["score"], r["code"]))[: ceil(len(rows) * 0.10)],
    )


def sessions_after(start, end):
    for offset in range(1, (end - start).days + 1):
        day = start + timedelta(days=offset)
        if exchange_day(day):
            yield day


def measure(cur, snapshot, dates):
    codes = [r["code"] for r in snapshot["rows"]]
    cur.execute(
        """select code, trade_date, open::float8 as opening, high::float8,
                  low::float8, close::float8
           from research.latest_pit where trade_date = any(%s) and code = any(%s)
             and volume > 0 and high >= close and close >= low and low > 0""",
        (dates, codes),
    )
    prices = {(r["code"], r["trade_date"]): r for r in cur}
    cur.execute(
        """select code, ex_date, ratio::float8 from research.corporate_actions
           where ex_date > %s and ex_date <= %s and action_type = any(%s) and code = any(%s)""",
        (snapshot["day"], dates[-1], list(ACTIONS), codes),
    )
    actions = defaultdict(list)
    for r in cur:
        actions[r["code"]].append((r["ex_date"], r["ratio"]))
    results = []
    for code in codes:
        entry = prices.get((code, dates[0]))
        opening = entry["opening"] if entry else None
        invalid_actions = {
            ex for ex, ratio in actions[code] if ratio is None or not isfinite(ratio) or ratio <= 0
        }
        if (
            opening is None
            or not entry["low"] <= opening <= entry["high"]
            or dates[0] in invalid_actions
        ):
            results.append(dict(code=code, status="unfilled", net=0.0))
            continue
        mark, last = opening, None
        for day in dates:
            if day in invalid_actions:
                break
            bar = prices.get((code, day))
            if bar and isfinite(bar["close"]):
                factor = prod(ratio for ex, ratio in actions[code] if dates[0] < ex <= day)
                mark, last = bar["close"] * factor, day
        net = mark * 0.9975 / (opening * 1.0015) - 1
        results.append(
            dict(
                code=code,
                status="closed" if last == dates[-1] else "stale_mark",
                net=net,
                last_mark=last,
            )
        )
    baseline = mean(r["net"] for r in results)
    return dict(
        entry_date=dates[0],
        exit_date=dates[-1],
        active=snapshot["active"],
        net_without_filter=baseline,
        net_with_filter=baseline if snapshot["active"] else 0.0,
        rows=results,
    )


def run(day, output=OUTPUT, preview=False):
    path = output / f"snapshot-{day}.json"
    with get_cursor() as cur, cur.connection.transaction():
        cur.execute("set transaction isolation level repeatable read, read only")
        snapshot = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.exists() and not preview
            else collect(cur, day)
        )
        summary = {key: val for key, val in snapshot.items() if key != "rows"}
        summary["ranked"] = len(snapshot["rows"])
        if preview:
            return summary
        save_once(path, dict(snapshot, captured_at=datetime.now(WIB)))
        matured = []
        for old in sorted(output.glob("snapshot-*.json")):
            signal = date.fromisoformat(old.stem.removeprefix("snapshot-"))
            if signal >= day:
                continue
            dates = list(sessions_after(signal, day))
            for hold in HORIZONS:
                target = output / f"outcome-{signal}-{hold}.json"
                if len(dates) < hold or target.exists():
                    continue
                cur.execute(
                    """select count(distinct date) as total from index_summary_daily
                       where code = 'COMPOSITE' and close > 0 and date = any(%s)""",
                    (dates[:hold],),
                )
                if cur.fetchone()["total"] != hold:
                    continue
                result = measure(cur, json.loads(old.read_text(encoding="utf-8")), dates[:hold])
                save_once(target, dict(signal_date=signal, hold=hold, **result))
                matured.append(target.name)
        return dict(summary, matured=matured)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", type=date.fromisoformat, required=True)
    sys.stdout.write(json.dumps(run(parser.parse_args().preview, preview=True), default=str) + "\n")
