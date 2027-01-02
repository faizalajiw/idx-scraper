from bisect import bisect_left
from collections import defaultdict
from functools import cache
from math import isfinite
from operator import attrgetter
from statistics import mean

from .pattern_lab import direction

VOLUME_THRESHOLD = 1.5
MOMENTUM_SESSIONS = 5
VOLUME_SESSIONS = 20
bar_day = attrgetter("day")


def breakout_evaluator(histories, sectors, sessions):
    indices = {day: i for i, day in enumerate(sessions)}

    def session_window(code, day, span):
        end = indices.get(day, -1)
        if end < span:
            return []
        bars = histories.get(code, [])
        stop = bisect_left(bars, day, key=bar_day) + 1
        window = bars[max(0, stop - span - 1) : stop]
        return window if [b.day for b in window] == sessions[end - span : end + 1] else []

    @cache
    def benchmarks(day):
        changes = {}
        groups = defaultdict(list)
        for code, sector in sectors.items():
            if not sector:
                continue
            window = session_window(code, day, MOMENTUM_SESSIONS)
            if window and window[0].close > 0:
                change = 100 * (window[-1].close / window[0].close - 1)
                changes[code] = change
                groups[sector].append(change)
        return (
            changes,
            {sector: (sum(v), len(v)) for sector, v in groups.items()},
            sum(changes.values()),
        )

    def evaluate(code, event):
        day = event.get("confirmed")
        side = direction(event)
        if not day or side not in ("up", "down") or event["state"] not in ("confirmed", "retest"):
            return None
        sign = 1 if side == "up" else -1

        window = session_window(code, day, VOLUME_SESSIONS)
        ratio = None
        if window:
            volumes = [bar.volume for bar in window]
            if all(v is not None and isfinite(v) and v > 0 for v in volumes):
                ratio = round(volumes[-1] / mean(volumes[:-1]), 2)

        window = session_window(code, day, MOMENTUM_SESSIONS)
        momentum = None
        if window and window[0].close > 0:
            momentum = round(100 * (window[-1].close / window[0].close - 1), 2)

        changes, groups, total = benchmarks(day)
        sector_edge = None
        sector = sectors.get(code)
        if sector in groups:
            sector_sum, members = groups[sector]
            own = changes.get(code, 0.0)
            included = int(code in changes)
            peers = members - included
            market_count = len(changes) - included
            if peers >= 3 and market_count > peers:
                sector_edge = round((sector_sum - own) / peers - (total - own) / market_count, 2)

        checks = (
            None if ratio is None else ratio >= VOLUME_THRESHOLD,
            None if momentum is None else sign * momentum > 0,
            None if sector_edge is None else sign * sector_edge > 0,
        )
        return dict(
            date=day,
            side=side,
            volume_ratio=ratio,
            momentum_pct=momentum,
            sector_edge_pp=sector_edge,
            passed=sum(check is True for check in checks),
            available=sum(check is not None for check in checks),
        )

    return evaluate
