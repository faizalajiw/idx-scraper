from .double_patterns import outcome
from .triangles import pivots


def triples(bars, *, latest=False, index=None):
    events = []
    last_center = {}
    for points in pivots(bars, count=5):
        (left, top, a), (_, _, b), (center, _, c), (_, _, d), (right, _, e) = points
        t = right + 2
        if center == last_center.get(top) or left < 5 or right - left > 60:
            continue
        if min(center - left, right - center) < 5:
            continue
        high, low = max(a, c, e), min(a, c, e)
        if low <= 0 or high - low > 0.015 * low:
            continue
        sign = -1 if top else 1
        trigger = min(b, d) if top else max(b, d)
        boundary = high if top else low
        inner = low if top else high
        if min(sign * (v - inner) for v in (b, d, bars[left - 5].close)) < 0.03 * inner:
            continue
        if any(
            sign * (bar.close - trigger) > 0 or sign * (bar.close - boundary) < 0
            for bar in bars[left:t]
        ):
            continue
        last_center[top] = center
        if latest and t < len(bars) - 21:
            continue
        event = dict(
            kind="Triple top" if top else "Triple bottom",
            points=[(bars[i].day, price) for i, _, price in points],
            trigger=trigger,
            boundary=boundary,
            detected=bars[t].day,
            changed=bars[t].day,
            state="detected",
        )
        track_breakout(event, bars, t, sign, latest, index)
        events.append(event)
    return events[::-1]


def track_breakout(event, bars, t, sign, latest, index):
    trigger, boundary = event["trigger"], event["boundary"]
    for k in range(t, min(t + 11, len(bars))):
        bar = bars[k]
        event["end"] = bar.day
        if sign * (bar.close - boundary) < 0:
            event.update(state="invalid", changed=bar.day)
            break
        if sign * (bar.close - trigger) <= 0:
            if k == t + 10:
                event.update(state="expired", changed=bar.day)
            continue
        event.update(
            state="confirmed",
            confirmed=bar.day,
            changed=bar.day,
            direction="down" if sign < 0 else "up",
        )
        if k >= 20 and bar.volume is not None:
            volumes = [b.volume for b in bars[k - 20 : k]]
            if all(v is not None and v > 0 for v in volumes):
                event["breakout_volume"] = 20 * bar.volume / sum(volumes)
        for follow in bars[k + 1 : k + 4]:
            if sign * (follow.close - trigger) < 0:
                event.update(state="failed", changed=follow.day)
                break
            if event["state"] == "confirmed" and follow.low <= trigger <= follow.high:
                event.update(state="retest", changed=follow.day)
        if not latest:
            event.update(outcome(bars, k, index or {}))
        break
