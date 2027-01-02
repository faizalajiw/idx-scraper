"""Closed daily bars only. A swing is available two sessions after its pivot."""

from .triangles import pivots
from .triples import track_breakout


def harmonic(x, a, b, c, d):
    if a in (x, b) or b == c or abs(a - x) < 0.03 * x:
        return None
    ab = (a - b) / (a - x)
    bc = (c - b) / (a - b)
    cd = (c - d) / (c - b)
    ad = (a - d) / (a - x)
    if not 0.35 <= ab <= 0.83 or cd <= 0:
        return None
    if 1.13 <= bc <= 1.618 and 1.618 <= cd <= 2.24 and 0.886 <= ad <= 1.13:
        name = "Shark"
    elif not 0.382 <= bc <= 0.886:
        return None
    elif abs(ab - 0.618) <= 0.04 and abs(ad - 0.786) <= 0.04 and 1.13 <= cd <= 1.618:
        name = "Gartley"
    elif 0.382 <= ab <= 0.50 and abs(ad - 0.886) <= 0.04 and 1.618 <= cd <= 2.618:
        name = "Bat"
    elif abs(ab - 0.786) <= 0.04 and 1.27 <= ad <= 1.618 and 1.618 <= cd <= 2.618:
        name = "Butterfly"
    elif 0.382 <= ab <= 0.618 and abs(ad - 1.618) <= 0.06 and 2.24 <= cd <= 3.618:
        name = "Crab"
    else:
        return None
    return name, [ab, bc, cd, ad]


def double_shape(bars, points):
    (i, top, a), (_, _, b), (j, _, c) = points
    sign = -1 if top else 1
    depth = min(sign * (b - a), sign * (b - c))
    if (
        i < 5
        or sign * (bars[i - 5].close - a) < 0.02 * a
        or not 8 <= j - i <= 45
        or abs(a - c) > 0.025 * a
        or depth < 0.04 * a
    ):
        return

    def width(k, price):
        return sum(
            abs((bar.high if top else bar.low) - price) <= depth * 0.2
            for bar in bars[k - 2 : k + 3]
        )

    first, last = width(i, a), width(j, c)
    if first == 1 and last >= 3:
        name = "Adam and Eve"
    elif first >= 3 and last == 1:
        name = "Eve and Adam"
    else:
        return
    yield name + (" top" if top else " bottom"), sign, b, max(a, c) if top else min(a, c), {}


def reversals(bars, points):
    (i, top, x), (_, _, a), (_, _, b), (_, _, c), (j, _, d) = points
    if not 10 <= j - i <= 60:
        return
    sign = -1 if top else 1
    prefix = "Bearish " if top else "Bullish "
    if (
        min(sign * (a - x), sign * (x - b), sign * (c - a)) >= 0.015 * x
        and abs(d - x) <= 0.025 * x
        and sign * (d - b) > 0
    ):
        yield prefix + "Quasimodo", sign, c, b, {}
    match = harmonic(x, a, b, c, d)
    if match and sign * (a - x) > 0:
        name, ratios = match
        trigger = min(bars[j].low, bars[j + 1].low) if top else max(bars[j].high, bars[j + 1].high)
        yield prefix + name, sign, trigger, d, {"ratios": ratios}


def six_swings(bars, points):
    i, top, _ = points[0]
    j = points[-1][0]
    if i < 5 or not 12 <= j - i <= 60:
        return
    highs = [v for _, is_high, v in points if is_high]
    lows = [v for _, is_high, v in points if not is_high]
    a, b, c = highs
    x, y, z = lows
    if min(a - x, b - y, c - z) <= 0:
        return
    middle = b - y
    if (
        b > max(a, c)
        and y < min(x, z)
        and middle >= 0.06 * b
        and max(a - x, c - z) <= 0.85 * middle
    ):
        prior = bars[i - 5].close
        if prior < x:
            yield "Diamond top", -1, z, b, {}
        elif prior > a:
            yield "Diamond bottom", 1, c, y, {}
    if not top or i < 10 or bars[i - 10].close > 0.92 * a:
        return
    drops = [(high - low) / high for high, low in zip(highs, lows, strict=True)]
    if not (
        drops[0] >= 0.05
        and drops[0] * 0.85 >= drops[1]
        and drops[1] * 0.85 >= drops[2] >= 0.01
        and x < y < z
        and max(highs) <= 1.06 * min(highs)
    ):
        return
    volumes = [bar.volume for bar in bars[i : j + 1]]
    if all(v and v > 0 for v in volumes) and sum(volumes[-3:]) < sum(volumes[:3]):
        yield "VCP", 1, max(highs), z, {"drops": drops}


def darvas(bars):
    for i in range(19, len(bars) - 4):
        ceiling = bars[i].high
        if ceiling <= max(b.high for b in bars[i - 19 : i]):
            continue
        floor = i + 1
        for j in range(i + 1, min(i + 16, len(bars))):
            if bars[j].high >= ceiling:
                break
            if bars[j].low <= bars[floor].low:
                floor = j
            if j - floor == 3:
                low = bars[floor].low
                if low > 0 and ceiling >= low * 1.03:
                    yield (
                        j,
                        [(i, True, ceiling), (floor, False, low)],
                        ("Darvas Box", 1, ceiling, low, {}),
                    )
                break


def candidates(bars):
    yield from darvas(bars)
    for count, detect in ((3, double_shape), (5, reversals), (6, six_swings)):
        for points in pivots(bars, count):
            for setup in detect(bars, points):
                yield points[-1][0] + 2, points, setup


def formations(bars, *, latest=False, index=None):
    events = []
    last = {}
    for t, points, (kind, sign, trigger, boundary, details) in candidates(bars):
        if t - last.get(kind, -11) <= 10 or sign * (trigger - boundary) <= 0:
            continue
        if kind != "Darvas Box" and sign * (bars[t - 1].close - trigger) > 0:
            continue
        last[kind] = t
        if latest and t < len(bars) - 21:
            continue
        event = dict(
            kind=kind,
            points=[(bars[i].day, v) for i, _, v in points],
            trigger=trigger,
            boundary=boundary,
            expected="up" if sign == 1 else "down",
            detected=bars[t].day,
            changed=bars[t].day,
            state="detected",
            **details,
        )
        track_breakout(event, bars, t, sign, latest, index)
        events.append(event)
    return sorted(events, key=lambda e: e["detected"], reverse=True)
