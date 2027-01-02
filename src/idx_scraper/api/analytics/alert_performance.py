import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile

from ...timeutil import WIB
from .. import services
from ..database import get_cursor
from .pattern_lab import direction
from .value_screen import (
    active_pattern_histories,
    get_value_screen,
    pattern_history,
)

HORIZONS = (1, 5, 10)
SNAPSHOT = Path("/app/state/alert-performance-v1.json")
log = logging.getLogger(__name__)


def event_samples(code, bars, groups, sessions, start):
    by_day = {bar.day: bar for bar in bars}
    candidates = {}
    for events in groups.values():
        for event in events:
            confirmed = event.get("confirmed")
            detected = event.get("detected")
            for stage, day in (("candidate", detected), ("breakout", confirmed)):
                if day is None or day < start or day not in sessions or day not in by_day:
                    continue
                if stage == "candidate" and (
                    confirmed == day or (event["state"] == "invalid" and event["changed"] == day)
                ):
                    continue
                side = (
                    direction(event)
                    if stage == "breakout"
                    else direction({"kind": event["kind"], "expected": event.get("expected")})
                )
                if side not in ("up", "down"):
                    continue
                key = (day, event["kind"])
                if key not in candidates or stage == "breakout":
                    candidates[key] = (stage, side, event)

    days = list(sessions)
    for (day, kind), (stage, side, event) in candidates.items():
        position = sessions[day]
        price = by_day[day].close
        sign = 1 if side == "up" else -1
        if price <= 0:
            continue
        metrics = {}
        for horizon in HORIZONS:
            forward = days[position + 1 : position + horizon + 1]
            if len(forward) != horizon or any(d not in by_day for d in forward):
                break
            window = [by_day[d] for d in forward]
            ret = sign * (window[-1].close / price - 1) * 100
            high = (max(b.high for b in window) / price - 1) * 100
            low = (min(b.low for b in window) / price - 1) * 100
            mfe, mae = (high, low) if sign == 1 else (-low, -high)
            metrics[str(horizon)] = [ret, max(mfe, 0), min(mae, 0)]
        failed = None
        if stage == "breakout" and "10" in metrics:
            failed = event["state"] == "failed" and (day < event["changed"] <= days[position + 10])
        yield dict(
            code=code,
            kind=kind,
            day=day.isoformat(),
            stage=stage,
            side=side,
            metrics=metrics,
            failed=failed,
        )


def summarize(samples):
    groups = defaultdict(list)
    for sample in samples:
        groups[sample["stage"], sample["kind"]].append(sample)
    rows = []
    for (stage, kind), group in sorted(groups.items()):
        periods = {}
        for horizon in map(str, HORIZONS):
            values = [s["metrics"][horizon] for s in group if horizon in s["metrics"]]
            if values:
                returns, mfe, mae = zip(*values, strict=True)
                periods[horizon] = dict(
                    n=len(values),
                    win=round(100 * sum(r > 0 for r in returns) / len(values), 2),
                    mean=round(mean(returns), 2),
                    mfe=round(mean(mfe), 2),
                    mae=round(mean(mae), 2),
                )
        outcomes = [s["failed"] for s in group if s["failed"] is not None]
        rows.append(
            dict(
                stage=stage,
                kind=kind,
                periods=periods,
                alerts=len(group),
                false_n=len(outcomes),
                false_pct=round(100 * mean(outcomes), 2) if outcomes else None,
            )
        )
    ordered = sorted(samples, key=lambda s: (s["day"], s["code"], s["kind"]), reverse=True)
    recent = [
        sample
        for stage in ("breakout", "candidate")
        for sample in [s for s in ordered if s["stage"] == stage][:20]
    ]
    return dict(rows=rows, recent=recent)


@lru_cache(maxsize=1)
def _read_snapshot(path, modified, size):
    return json.loads(path.read_bytes())


def read_snapshot(path=SNAPSHOT):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return _read_snapshot(path, stat.st_mtime_ns, stat.st_size)


def publish(*, allow_latest=False):
    fresh = services.get_freshness()
    if fresh.get("withhold") is not False or fresh["panel_latest"] != fresh["index_latest"]:
        log.info("Waiting for aligned EOD prices and index")
        return
    day = fresh["panel_latest"]
    if not day or (not allow_latest and str(day) != datetime.now(WIB).date().isoformat()):
        log.info("Waiting for today's EOD")
        return
    current = read_snapshot()
    if current and current["date"] == str(day):
        log.info("Snapshot already published for %s", day)
        return
    screen = get_value_screen()
    if str(screen.price_date) != str(day) or not screen.universe:
        raise RuntimeError("Screener snapshot has not caught up with EOD")
    day = date.fromisoformat(str(day))
    start = day - timedelta(days=89)
    with get_cursor() as cur:
        cur.execute(
            """select date from index_summary_daily
            where code='COMPOSITE' and date between %s and %s and close>0
            and extract(isodow from date)<=5 order by date""",
            (start, day),
        )
        sessions = {row["date"]: i for i, row in enumerate(cur.fetchall())}
    if day not in sessions or len(sessions) <= max(HORIZONS):
        raise RuntimeError("Incomplete IDX session calendar")
    histories = active_pattern_histories(screen)
    by_code = {}
    for code, bars in histories.items():
        samples = list(event_samples(code, bars, pattern_history(bars, {}), sessions, start))
        if samples:
            by_code[code] = samples
    samples = [sample for rows in by_code.values() for sample in rows]
    snapshot = dict(
        date=day.isoformat(),
        start=start.isoformat(),
        stocks=len(histories),
        market=summarize(samples),
        by_code=by_code,
    )
    with NamedTemporaryFile(dir=SNAPSHOT.parent, delete=False) as pending:
        path = Path(pending.name)
        try:
            pending.write(json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode())
            pending.close()
            path.replace(SNAPSHOT)
        finally:
            path.unlink(missing_ok=True)
    log.info("Published %s: %d alerts from %d stocks", day, len(samples), len(histories))


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--latest", action="store_true")
    publish(allow_latest=parser.parse_args().latest)
