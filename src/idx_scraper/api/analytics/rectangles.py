"""Horizontal ranges with alternating tests and frozen breakout levels."""

from .double_patterns import outcome

WINDOW = 20
WAIT = 10


def bounds(window):
    low = min(b.low for b in window)
    high = max(b.high for b in window)
    if not 1.03 <= high / low <= 1.12:
        return None
    tolerance = min(low * 0.01, (high - low) * 0.15)
    touches = []
    previous = -2
    for i, bar in enumerate(window):
        top = bar.high >= high - tolerance
        bottom = bar.low <= low + tolerance
        # A daily bar touching both edges cannot establish their order.
        if top == bottom or i - previous < 2:
            continue
        level = high if top else low
        if not touches or touches[-1][1] != level:
            touches.append((bar.day, level))
            previous = i
    if len(touches) >= 4:
        return low, high, touches
    return None


def rectangles(bars, *, latest=False, index=None):
    result = []
    previous = -WAIT - 1
    start = max(WINDOW - 1, len(bars) - 21 - WAIT) if latest else WINDOW - 1
    for t in range(start, len(bars)):
        window = bars[t - WINDOW + 1 : t + 1]
        box = bounds(window)
        if not box:
            continue
        # Overlapping qualifying windows belong to the same episode.
        gap = t - previous
        previous = t
        if gap <= WAIT or (latest and t < len(bars) - 21):
            continue
        low, high, touches = box
        event = dict(
            kind="Rectangle",
            start=window[0].day,
            detected=bars[t].day,
            changed=bars[t].day,
            low=low,
            high=high,
            points=touches,
            state="detected",
        )
        for k in range(t + 1, min(t + WAIT + 1, len(bars))):
            price = bars[k].close
            if low <= price <= high:
                if k == t + WAIT:
                    event.update(state="expired", changed=bars[k].day)
                continue
            up = price > high
            line = high if up else low
            event.update(
                state="confirmed",
                confirmed=bars[k].day,
                changed=bars[k].day,
                direction="up" if up else "down",
            )
            for bar in bars[k + 1 : k + 4]:
                if (bar.close - line) * (1 if up else -1) < 0:
                    event.update(state="failed", changed=bar.day)
                    break
                if event["state"] == "confirmed" and bar.low <= line <= bar.high:
                    event.update(state="retest", changed=bar.day)
            if not latest:
                event.update(outcome(bars, k, index or {}))
            break
        result.append(event)
    return result[::-1]
