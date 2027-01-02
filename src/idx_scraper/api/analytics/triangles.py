"""Daily triangles, wedges, channels and broadening formations. Freeze both lines once the fourth pivot becomes observable."""

from .double_patterns import outcome

WINDOW = 30
WAIT = 10


def pivots(bars, count=4):
    turns = []
    for i in range(2, len(bars) - 2):
        bar = bars[i]
        group = bars[i - 2 : i + 3]
        top = bar.high > bars[i + 1].high and bar.high == max(x.high for x in group)
        bottom = bar.low < bars[i + 1].low and bar.low == min(x.low for x in group)
        if top == bottom:
            continue
        point = (i, top, bar.high if top else bar.low)
        if turns and top == turns[-1][1]:
            if (point[2] - turns[-1][2]) * (1 if top else -1) < 0:
                continue
            turns.pop()
        turns.append(point)
        if len(turns) >= count:
            yield turns[-count:]


def geometry(bars, points):
    start = points[0][0]
    t = points[-1][0] + 2
    if not 10 <= t - start < WINDOW:
        return None
    lines = {}
    for (i, top, a), (j, _, b) in zip(points[:2], points[2:], strict=True):
        if j - i < 5:
            return None
        slope = (b - a) / (j - i)
        lines[top] = (a - slope * (i - start), slope)
    (high, dh), (low, dl) = lines[True], lines[False]
    flat = bars[t].close * 0.0005
    spread = abs(dh - dl)
    parallel = (
        dh * dl > 0
        and min(abs(dh), abs(dl)) >= 2 * flat
        and spread <= 0.25 * max(abs(dh), abs(dl))
        and spread * (t - start) <= min(0.12 * (high - low), 0.02 * bars[t].close)
    )
    expanding = dh >= 2 * flat and dl <= -2 * flat
    if expanding:
        kind = "Broadening formation"
    elif parallel:
        kind = "Ascending channel" if dh > 0 else "Descending channel"
        dh = dl = (dh + dl) / 2
        high = max(price - (i - start) * dh for i, top, price in points if top)
        low = min(price - (i - start) * dl for i, top, price in points if not top)
    elif abs(dh) <= flat and dl >= 2 * flat:
        kind = "Ascending triangle"
    elif abs(dl) <= flat and dh <= -2 * flat:
        kind = "Descending triangle"
    elif dh <= -flat * 2 and dl >= 2 * flat:
        kind = "Symmetrical triangle"
    elif 2 * flat <= dh < dl:
        kind = "Rising wedge"
    elif dh < dl <= -2 * flat:
        kind = "Falling wedge"
    else:
        return None
    width = high - low
    remaining = width + (dh - dl) * (t - start)
    if low <= 0 or width < low * 0.03:
        return None
    if expanding:
        if remaining < 1.15 * width or low + (t - start) * dl <= 0:
            return None
    elif not parallel and (not 0 < remaining <= 0.85 * width or remaining <= dl - dh):
        return None
    for n, bar in enumerate(bars[start : t + 1]):
        ceiling, floor = high + n * dh, low + n * dl
        if (
            not floor - 1e-8 <= bar.close <= ceiling + 1e-8
            or bar.high > ceiling * 1.01
            or bar.low < floor * 0.99
        ):
            return None
    return kind, high, low, dh, dl


def triangles(bars, *, latest=False, index=None):
    return converging_patterns(bars, latest=latest, index=index)[0]


def converging_patterns(bars, *, latest=False, index=None):
    return trend_patterns(bars, latest=latest, index=index)[:2]


def trend_patterns(bars, *, latest=False, index=None):
    return line_patterns(bars, latest=latest, index=index)[:3]


def line_patterns(bars, *, latest=False, index=None):
    broadenings = []
    channels = []
    triangles_found = []
    wedges = []
    last = {}
    for points in pivots(bars):
        setup = geometry(bars, points)
        if not setup:
            continue
        kind, high, low, dh, dl = setup
        start = points[0][0]
        t = points[-1][0] + 2
        if t - last.get(kind, -WAIT - 1) <= WAIT:
            continue
        last[kind] = t
        if latest and t < len(bars) - 21:
            continue
        event = dict(
            kind=kind,
            start=bars[start].day,
            detected=bars[t].day,
            changed=bars[t].day,
            start_high=high,
            start_low=low,
            state="detected",
            points=[(bars[i].day, price) for i, _, price in points],
        )
        for k in range(t, min(len(bars), t + WAIT + 1)):
            upper = high + (k - start) * dh
            lower = low + (k - start) * dl
            if upper <= lower + 1e-8 or lower <= 0:
                event.update(state="expired", changed=bars[k].day)
                break
            event.update(high=upper, low=lower, end=bars[k].day)
            if lower - 1e-8 <= bars[k].close <= upper + 1e-8:
                if k == t + WAIT:
                    event.update(state="expired", changed=bars[k].day)
                continue
            up = bars[k].close > upper
            event.update(
                state="confirmed",
                direction="up" if up else "down",
                confirmed=bars[k].day,
                changed=bars[k].day,
            )
            if not kind.endswith("triangle") and k >= 20:
                volumes = [bar.volume for bar in bars[k - 20 : k]]
                if bars[k].volume is not None and all(v is not None and v > 0 for v in volumes):
                    event["breakout_volume"] = bars[k].volume * 20 / sum(volumes)
            for n, bar in enumerate(bars[k + 1 : k + 4], 1):
                if upper + n * dh <= lower + n * dl + 1e-8:
                    break
                line = upper + n * dh if up else lower + n * dl
                if (bar.close - line) * (1 if up else -1) < -1e-8:
                    event.update(state="failed", changed=bar.day)
                    break
                if event["state"] == "confirmed" and bar.low <= line <= bar.high:
                    event.update(state="retest", changed=bar.day)
            if not latest:
                event.update(outcome(bars, k, index or {}))
                event["followed3"] = event["followed3"] and upper + 3 * dh > lower + 3 * dl + 1e-8
            break
        if kind == "Broadening formation":
            broadenings.append(event)
        elif kind.endswith("channel"):
            channels.append(event)
        elif kind.endswith("wedge"):
            wedges.append(event)
        else:
            triangles_found.append(event)
    return triangles_found[::-1], wedges[::-1], channels[::-1], broadenings[::-1]
