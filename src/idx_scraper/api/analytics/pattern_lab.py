from collections import defaultdict
from itertools import pairwise
from statistics import mean, median

from .triangles import pivots

LIVE = {"detected", "forming", "confirmed", "retest"}
REGIMES = ("bullish", "sideways", "bearish")


def market_regimes(rows):
    result = {}
    for i in range(20, len(rows)):
        change = rows[i]["price"] / rows[i - 20]["price"] - 1
        result[rows[i]["date"]] = (
            "bullish" if change > 0.02 else "bearish" if change < -0.02 else "sideways"
        )
    return result


def direction(event):
    if side := event.get("direction") or event.get("expected"):
        return side
    kind = event["kind"].lower()
    if (
        kind.startswith(("bull", "inverse"))
        or kind.endswith("bottom")
        or kind in {"vcp", "darvas box", "falling wedge", "cup and handle", "ascending triangle"}
    ):
        return "up"
    if (
        kind.startswith("bear")
        or kind.endswith("top")
        or kind
        in {"rising wedge", "head and shoulders", "inverted cup and handle", "descending triangle"}
    ):
        return "down"
    return None


def confluence(event, bars, flow):
    side = direction(event)
    if side is None or not bars:
        return None
    up = side == "up"
    changes = [b.close - a.close for a, b in pairwise(bars[-15:])] if len(bars) >= 15 else []
    momentum = sum(abs(d) for d in changes)
    rsi = 100 * sum(max(0, d) for d in changes) / momentum if momentum else None
    trend = (
        mean(b.close for b in bars[-20:]) > mean(b.close for b in bars[-50:])
        if len(bars) >= 50
        else None
    )
    direction_rsi = None if rsi is None else rsi >= 55 if up else rsi <= 45
    volume = flow.get("volume_ratio")
    net = flow.get("net")
    parts = [
        ("Konfirmasi pola", 30, 30 if event["state"] in {"confirmed", "retest"} else 15),
        ("Volume relatif ≥ 1,5×", 20, None if volume is None else 20 if volume >= 1.5 else 0),
        ("Momentum RSI 14", 15, None if direction_rsi is None else 15 if direction_rsi else 0),
        ("Arah MA20/50", 20, None if trend is None else 20 if trend == up else 0),
        (
            "Arus asing 10 bar",
            15,
            None
            if net is None or flow.get("flow") is None
            else 15
            if net != 0 and (net > 0) == up
            else 0,
        ),
    ]
    return dict(
        side=side,
        score=sum(v or 0 for _, _, v in parts),
        coverage=sum(weight for _, weight, v in parts if v is not None),
        parts=parts,
    )


def aggregate(bars, weekly):
    groups = defaultdict(list)
    for bar in bars:
        iso = bar.day.isocalendar()
        key = (iso.year, iso.week) if weekly else (bar.day.year, bar.day.month)
        groups[key].append(bar)
    periods = []
    for bucket in list(groups.values())[:-1]:
        last = bucket[-1]
        periods.append(
            last._replace(
                high=max(b.high for b in bucket),
                low=min(b.low for b in bucket),
                open=bucket[0].open,
                volume=None
                if any(b.volume is None for b in bucket)
                else sum(b.volume for b in bucket),
                value=None
                if any(b.value is None for b in bucket)
                else sum(b.value for b in bucket),
            )
        )
    return periods


def recent_patterns(groups, days):
    latest = {}
    for events in groups.values():
        for e in events:
            if e["state"] in LIVE and e["changed"] in days:
                old = latest.get(e["kind"])
                if old is None or e["changed"] > old["changed"]:
                    latest[e["kind"]] = e
    return list(latest.values())


def time_cycles(bars):
    points = []
    for first, second in pivots(bars, count=2):
        if not points:
            points.extend((first, second))
        elif points[-1][1] == second[1]:
            points[-1] = second
        else:
            points.append(second)
    results = []
    for high in (True, False):
        dates = [i for i, is_high, _ in points if is_high == high][-7:]
        gaps = [j - i for i, j in pairwise(dates)]
        if len(gaps) >= 3:
            elapsed = len(bars) - 1 - dates[-1]
            typical = median(gaps)
            results.append(
                dict(
                    pivot="high" if high else "low",
                    as_of=bars[dates[-1]].day,
                    samples=len(gaps),
                    interval=typical,
                    elapsed=elapsed,
                    remaining=typical - elapsed,
                )
            )
    return results


def outcomes(bars, events, market):
    positions = {bar.day: i for i, bar in enumerate(bars)}
    seen = set()
    samples = []
    for event in events:
        confirmed = event.get("confirmed")
        ratio = event.get("returns", {}).get("10")
        if confirmed not in positions or not ratio or (confirmed, event["kind"]) in seen:
            continue
        i = positions[confirmed]
        if i + 10 >= len(bars):
            continue
        seen.add((confirmed, event["kind"]))
        samples.append((i, event["kind"], (ratio - 1) * 100 - 0.4, market.get(confirmed)))
    return samples


def walk_forward(samples, size, train=180, test=40, hold=10):
    folds = []
    start = max(train, size - 4 * test)
    for cut in range(start, size - test + 1, test):
        training = defaultdict(list)
        for i, kind, net, _ in samples:
            if cut - train <= i < cut - hold:
                training[kind].append(net)
        eligible = [(mean(v), kind, len(v)) for kind, v in training.items() if len(v) >= 3]
        if not eligible:
            continue
        train_mean, best, count = max(eligible)
        held = [net for i, kind, net, _ in samples if kind == best and cut <= i < cut + test - hold]
        folds.append(
            dict(
                start=cut,
                end=cut + test - 1,
                kind=best,
                train_n=count,
                train_mean=train_mean,
                n=len(held),
                mean=mean(held) if held else None,
                wins=sum(v > 0 for v in held),
            )
        )
    return folds


def weak_breakouts(events, bars):
    by_day = {b.day: i for i, b in enumerate(bars)}
    result = {}
    for event in events:
        confirmed = event.get("confirmed")
        i = by_day.get(confirmed, -1)
        if event["state"] not in {"confirmed", "retest"} or i < max(20, len(bars) - 5):
            continue
        baseline = [b.volume for b in bars[i - 20 : i]]
        volume = bars[i].volume
        if volume and all(v and v > 0 for v in baseline):
            ratio = volume / mean(baseline)
            if ratio < 1:
                result[event["kind"], confirmed] = dict(
                    kind=event["kind"], date=confirmed, ratio=ratio
                )
    return sorted(result.values(), key=lambda row: (row["date"], row["kind"]), reverse=True)


def research_panel(bars, groups, market, flow, history):
    events = [e for patterns in groups.values() for e in patterns]
    days = {b.day for b in bars[-21:]}
    active = recent_patterns(groups, days)
    scores = []
    for event in active:
        score = confluence(event, bars, flow)
        if score is not None:
            scores.append(dict(kind=event["kind"], state=event["state"], **score))
    scores.sort(key=lambda row: (-row["score"], row["kind"]))
    timeframe = {}
    for label in ("weekly", "monthly"):
        period = aggregate(bars, label == "weekly")
        latest = recent_patterns(history(period, {}), {b.day for b in period[-6:]})
        timeframe[label] = [
            dict(kind=e["kind"], direction=direction(e), state=e["state"], changed=e["changed"])
            for e in latest
        ]
    samples = outcomes(bars, events, market)
    by_regime = defaultdict(list)
    for _, kind, value, regime in samples:
        if regime:
            by_regime[kind, regime].append(value)
    rows = [
        dict(kind=k, regime=r, n=len(v), mean=mean(v), wins=sum(x > 0 for x in v))
        for (k, r), v in by_regime.items()
    ]
    folds = walk_forward(samples, len(bars))
    for fold in folds:
        fold["start"] = bars[fold["start"]].day
        fold["end"] = bars[fold["end"]].day
    last_days = {b.day for b in bars[-5:]}
    alerts = {
        (e["kind"], day, status)
        for e in events
        for day, status in (
            (e.get("detected"), "detected"),
            (e.get("confirmed"), "confirmed"),
            (e["changed"], "failed" if e["state"] == "failed" else None),
        )
        if day in last_days and status
    }
    return dict(
        scores=scores,
        weak_breakouts=weak_breakouts(events, bars),
        timeframe=timeframe,
        regime=market.get(bars[-1].day),
        by_regime=rows,
        cycles=time_cycles(bars),
        folds=folds,
        alerts=[
            dict(kind=k, date=d, status=s)
            for k, d, s in sorted(alerts, key=lambda a: (a[1], a[0], a[2]), reverse=True)
        ],
    )
