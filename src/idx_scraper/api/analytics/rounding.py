from .triples import track_breakout

SPANS = range(60, 19, -1)
ARCS = {span: tuple((2 * i / span - 1) ** 2 for i in range(span + 1)) for span in SPANS}


def arc(prices, start, span):
    window = prices[start : start + span + 1]
    rim = window[0]
    if max(window) > rim:
        return None
    extreme = min(window)
    depth = rim - extreme
    if rim == 0 or depth <= 0 or depth < 0.08 * abs(rim) or window[-1] < rim - 0.25 * depth:
        return None
    center = window.index(extreme)
    if not 0.3 * span <= center <= 0.7 * span:
        return None
    if sum(v <= extreme + depth * 0.25 for v in window) < 0.35 * span:
        return None
    error = sum(
        (price - extreme - depth * target) ** 2
        for price, target in zip(window, ARCS[span], strict=True)
    )
    if error > len(window) * (depth * 0.16) ** 2:
        return None
    return center, depth


def roundings(bars, *, latest=False, index=None):
    events = []
    for sign in (1, -1):
        prices = [sign * b.close for b in bars]
        starts = {
            i
            for i in range(len(prices) - min(SPANS))
            if prices[i] > prices[i + 1] and prices[i] == max(prices[max(0, i - 2) : i + 3])
        }
        last_end = -1
        for t in range(min(SPANS), len(bars)):
            if prices[t] <= prices[t - 3]:
                continue
            for span in SPANS:
                start = t - span
                if start <= last_end or start not in starts:
                    continue
                result = arc(prices, start, span)
                if result is None:
                    continue
                center, depth = result
                last_end = t
                if latest and t < len(bars) - 21:
                    break
                indices = sorted({start + i * span // 10 for i in range(11)} | {start + center})
                event = dict(
                    kind="Rounding bottom" if sign == 1 else "Rounding top",
                    points=[(bars[i].day, bars[i].close) for i in indices],
                    trigger=bars[start].close,
                    boundary=bars[start + center].close,
                    span=span,
                    depth_pct=100 * depth / bars[start].close,
                    detected=bars[t].day,
                    changed=bars[t].day,
                    state="detected",
                )
                track_breakout(event, bars, t, sign, latest, index)
                events.append(event)
                break
    return sorted(events, key=lambda e: e["detected"], reverse=True)
