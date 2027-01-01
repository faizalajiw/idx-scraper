from .double_patterns import outcome
from .triangles import pivots


def shoulders(bars, *, latest=False, index=None):
    events = []
    last_head = None
    for points in pivots(bars, count=5):
        (left, top, a), (first, _, b), (center, _, head), (second, _, d), (right, _, e) = points
        detected = right + 2
        if center == last_head:
            continue
        if left < 5 or not 10 <= right - left <= 40:
            continue
        if not 1 / 3 <= (center - left) / (right - center) <= 3:
            continue
        sign = 1 if top else -1
        if abs(a - e) > 0.04 * a or abs(b - d) > 0.05 * b:
            continue
        if min(sign * (head - a), sign * (head - e)) < 0.02 * a:
            continue
        if min(sign * (a - b), sign * (e - d), sign * (a - bars[left - 5].close)) < 0.02 * a:
            continue
        slope = (d - b) / (second - first)
        if any(
            sign * (bars[i].close - (b + slope * (i - first))) < -1e-8
            for i in range(first, detected)
        ):
            continue
        last_head = center
        if latest and detected < len(bars) - 21:
            continue
        event = dict(
            kind="Head and shoulders" if top else "Inverse head and shoulders",
            points=[(bars[i].day, price) for i, _, price in points],
            detected=bars[detected].day,
            changed=bars[detected].day,
            state="detected",
        )
        for k in range(detected, min(len(bars), detected + 11)):
            line = b + slope * (k - first)
            event.update(neckline=line, end=bars[k].day)
            if sign * (bars[k].close - head) > 0:
                event.update(state="invalid", changed=bars[k].day)
                break
            if sign * (bars[k].close - line) >= -1e-8:
                if k == detected + 10:
                    event.update(state="expired", changed=bars[k].day)
                continue
            event.update(
                state="confirmed",
                confirmed=bars[k].day,
                changed=bars[k].day,
                direction="down" if top else "up",
            )
            for n, bar in enumerate(bars[k + 1 : k + 4], 1):
                projected = line + slope * n
                if sign * (bar.close - projected) > 1e-8:
                    event.update(state="failed", changed=bar.day)
                    break
                if event["state"] == "confirmed" and bar.low <= projected <= bar.high:
                    event.update(state="retest", changed=bar.day)
            if not latest:
                event.update(outcome(bars, k, index or {}))
            break
        events.append(event)
    return events[::-1]
