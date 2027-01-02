from .double_patterns import outcome


def shape(high, low, left, right):
    span = right - left
    rim = max(high[left], high[right])
    if abs(high[left] - high[right]) > 0.03 * abs(rim):
        return None
    base = min(range(left + 1, right), key=low.__getitem__)
    depth = rim - low[base]
    if (
        not 0.08 * abs(rim) <= depth <= 0.45 * abs(rim)
        or not 0.25 * span <= base - left <= 0.75 * span
    ):
        return None
    if max(high[left + 1 : right]) > rim:
        return None
    floor = low[base] + depth * 0.25
    bottom = [i for i in range(left + 1, right) if low[i] <= floor]
    if len(bottom) < max(4, span * 0.3):
        return None
    if max(low[bottom[0] : bottom[-1] + 1]) > low[base] + depth * 0.5:
        return None
    if max(low[(left + base) // 2], low[(base + right) // 2]) > rim - 0.3 * depth:
        return None
    handle = min(range(right + 1, right + 4), key=low.__getitem__)
    if high[right] - low[handle] < 0.1 * depth or low[handle] < rim - depth / 2:
        return None
    return base, handle, rim, depth


def cups(bars, *, latest=False, index=None):
    events = []
    for sign in (1, -1):
        high = [b.high if sign == 1 else -b.low for b in bars]
        low = [b.low if sign == 1 else -b.high for b in bars]
        peaks = []
        previous = -20
        for right in range(2, len(bars) - 3):
            if high[right] != max(high[right - 2 : right + 4]) or high[right] <= high[right + 1]:
                continue
            peaks.append(right)
            t = right + 3
            if t - previous <= 10:
                continue
            for left in reversed(peaks):
                if right - left < 15:
                    continue
                if right - left > 60:
                    break
                geometry = shape(high, low, left, right)
                if not geometry:
                    continue
                previous = t
                if latest and t < len(bars) - 21:
                    break
                base, handle, rim, depth = geometry
                points = [
                    (bars[i].day, sign * price)
                    for i, price in (
                        (left, high[left]),
                        ((left + base) // 2, low[(left + base) // 2]),
                        (base, low[base]),
                        ((base + right) // 2, low[(base + right) // 2]),
                        (right, high[right]),
                        (handle, low[handle]),
                    )
                ]
                event = dict(
                    kind="Cup and handle" if sign == 1 else "Inverted cup and handle",
                    points=points,
                    rim=sign * rim,
                    depth_pct=100 * depth / abs(rim),
                    detected=bars[t].day,
                    changed=bars[t].day,
                    state="detected",
                    end=bars[t].day,
                )
                track(event, bars, sign, t, rim, depth, latest, index)
                events.append(event)
                break
    return sorted(events, key=lambda e: e["detected"], reverse=True)


def track(event, bars, sign, t, rim, depth, latest, index):
    for k in range(t + 1, min(t + 11, len(bars))):
        bar = bars[k]
        event["end"] = bar.day
        extreme = bar.low if sign == 1 else -bar.high
        if extreme < rim - depth / 2:
            event.update(state="invalid", changed=bar.day)
            return
        if sign * bar.close <= rim:
            if k == t + 10:
                event.update(state="expired", changed=bar.day)
            continue
        volumes = [b.volume for b in bars[t - 2 : k]]
        if not bar.volume or not all(v and v > 0 for v in volumes):
            event.update(state="invalid", changed=bar.day)
            return
        event["breakout_volume"] = bar.volume * len(volumes) / sum(volumes)
        if event["breakout_volume"] <= 1:
            event.update(state="invalid", changed=bar.day)
            return
        event.update(
            state="confirmed",
            confirmed=bar.day,
            changed=bar.day,
            direction="up" if sign == 1 else "down",
        )
        for follow in bars[k + 1 : k + 4]:
            if sign * follow.close < rim:
                event.update(state="failed", changed=follow.day)
                break
            if event["state"] == "confirmed" and follow.low <= event["rim"] <= follow.high:
                event.update(state="retest", changed=follow.day)
        if not latest:
            event.update(outcome(bars, k, index or {}))
        return
