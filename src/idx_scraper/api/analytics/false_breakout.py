from math import isfinite
from statistics import mean

from .pattern_lab import direction

FAILURE_SESSIONS = 10
DETECTOR_WINDOW = 3
CLOSE_BUFFER_PCT = 1.0
WEAK_VOLUME_THRESHOLD = 1.0
VOLUME_SESSIONS = 20


def _volume_ratio(bars, end_idx):
    if end_idx < VOLUME_SESSIONS:
        return None
    window = bars[end_idx - VOLUME_SESSIONS : end_idx + 1]
    volumes = [bar.volume for bar in window]
    if not all(v is not None and isfinite(v) and v > 0 for v in volumes):
        return None
    return round(volumes[-1] / mean(volumes[:-1]), 2)


def _breakout_line(event, index, side, confirmed):
    if "trigger" in event:
        level = float(event["trigger"])
        return (lambda _i: level) if isfinite(level) and level > 0 else None
    if "rim" in event:
        level = float(event["rim"])
        return (lambda _i: level) if isfinite(level) and level > 0 else None
    if "neckline" in event:
        points = event.get("points") or []
        confirm_idx = index.get(confirmed)
        if confirm_idx is None or len(points) < 4:
            return None
        first = index.get(points[1][0])
        second = index.get(points[3][0])
        if first is None or second is None or second == first:
            return None
        base = float(event["neckline"])
        slope = (float(points[3][1]) - float(points[1][1])) / (second - first)
        return lambda i: value if (value := base + slope * (i - confirm_idx)) > 0 else None
    if all(key in event for key in ("start_high", "start_low", "high", "low", "start", "end")):
        start_idx = index.get(event["start"])
        end_idx = index.get(event["end"])
        if start_idx is None or end_idx is None or end_idx <= start_idx:
            return None
        span = end_idx - start_idx
        dh = (float(event["high"]) - float(event["start_high"])) / span
        dl = (float(event["low"]) - float(event["start_low"])) / span
        high = float(event["high"])
        low = float(event["low"])

        def converging(i):
            upper = high + (i - end_idx) * dh
            lower = low + (i - end_idx) * dl
            if upper <= lower + 1e-8 or lower <= 0:
                return None
            return upper if side == "up" else lower

        return converging
    if "high" in event and "low" in event:
        level = float(event["high"] if side == "up" else event["low"])
        return (lambda _i: level) if isfinite(level) and level > 0 else None
    points = event.get("points") or []
    if len(points) >= 2:
        level = float(points[1][1])
        return (lambda _i: level) if isfinite(level) and level > 0 else None
    return None


def _weak_reasons(sign, confirmation, bars, confirm_idx):
    reasons = []
    volume = (
        confirmation["volume_ratio"]
        if confirmation is not None
        else _volume_ratio(bars, confirm_idx)
    )
    if volume is not None and volume < WEAK_VOLUME_THRESHOLD:
        reasons.append("weak_volume")
    if confirmation is not None:
        momentum = confirmation["momentum_pct"]
        if momentum is not None and sign * momentum <= 0:
            reasons.append("weak_momentum")
        sector_edge = confirmation["sector_edge_pp"]
        if sector_edge is not None and sign * sector_edge <= 0:
            reasons.append("weak_sector")
    return reasons


def false_breakout_evaluator(histories):
    indexes = {}

    def day_index(code):
        if code not in indexes:
            bars = histories.get(code, [])
            indexes[code] = (bars, {bar.day: i for i, bar in enumerate(bars)})
        return indexes[code]

    def evaluate(code, event, confirmation=None):
        state = event.get("state")
        confirmed = event.get("confirmed")
        side = direction(event)
        if (
            not confirmed
            or side not in ("up", "down")
            or state not in ("confirmed", "retest", "failed")
        ):
            return None

        bars, index = day_index(code)
        confirm_idx = index.get(confirmed)
        if confirm_idx is None:
            return None
        line_at = _breakout_line(event, index, side, confirmed)
        if line_at is None:
            return None

        sign = 1 if side == "up" else -1
        last_idx = len(bars) - 1

        if state == "failed":
            fail_day = event.get("changed")
            fail_idx = index.get(fail_day)
            if fail_idx is None or fail_idx <= confirm_idx:
                return None
            level = line_at(fail_idx)
            if level is None or level <= 0:
                return None
            fail_bar = bars[fail_idx]
            latest_line = line_at(last_idx) if last_idx > fail_idx else None
            reclaimed = bool(
                latest_line is not None and sign * (bars[last_idx].close - latest_line) > 1e-8
            )
            reasons = ["close_inside", *_weak_reasons(sign, confirmation, bars, confirm_idx)]
            return dict(
                status="failed",
                date=fail_day,
                confirmed=confirmed,
                side=side,
                sessions_after=fail_idx - confirm_idx,
                level=round(level, 2),
                close_price=round(fail_bar.close, 2),
                distance_pct=round(sign * (fail_bar.close / level - 1) * 100, 2),
                reclaimed=reclaimed,
                reasons=reasons,
            )

        end_scan = min(confirm_idx + FAILURE_SESSIONS, last_idx)
        for idx in range(confirm_idx + 1, end_scan + 1):
            level = line_at(idx)
            if level is None:
                break
            bar = bars[idx]
            if sign * (bar.close - level) < -1e-8:
                sessions_after = idx - confirm_idx
                latest_line = line_at(last_idx) if last_idx > idx else None
                reclaimed = bool(
                    latest_line is not None and sign * (bars[last_idx].close - latest_line) > 1e-8
                )
                reasons = ["close_inside", *_weak_reasons(sign, confirmation, bars, confirm_idx)]
                return dict(
                    status="failed" if sessions_after <= DETECTOR_WINDOW else "late_failed",
                    date=bar.day,
                    confirmed=confirmed,
                    side=side,
                    sessions_after=sessions_after,
                    level=round(level, 2),
                    close_price=round(bar.close, 2),
                    distance_pct=round(sign * (bar.close / level - 1) * 100, 2),
                    reclaimed=reclaimed,
                    reasons=reasons,
                )

        elapsed = last_idx - confirm_idx
        if 0 <= elapsed <= FAILURE_SESSIONS:
            level = line_at(last_idx)
            if level is None or level <= 0:
                return None
            latest = bars[last_idx]
            distance_pct = round(sign * (latest.close / level - 1) * 100, 2)
            reasons = _weak_reasons(sign, confirmation, bars, confirm_idx)
            if 0 <= distance_pct <= CLOSE_BUFFER_PCT:
                reasons.append("near_level")
            if elapsed > 0:
                extreme = latest.low if side == "up" else latest.high
                if sign * (extreme - level) < -1e-8:
                    reasons.append("wick_rejection")
            if len(reasons) >= 2:
                return dict(
                    status="risk",
                    date=latest.day,
                    confirmed=confirmed,
                    side=side,
                    sessions_after=elapsed,
                    level=round(level, 2),
                    close_price=round(latest.close, 2),
                    distance_pct=distance_pct,
                    reclaimed=False,
                    reasons=reasons,
                )
        return None

    return evaluate
