"""Double reversal candidates, observed only after both right-hand bars close."""

from statistics import median


def doubles(bars, *, latest=False, index=None):
    result = []
    index = index or {}
    for kind, side in (("Double bottom", 1), ("Double top", -1)):
        values = [-b.low if side == 1 else b.high for b in bars]
        last = None
        for j in range(2, len(bars) - 1):
            if values[j] <= values[j + 1] or values[j] < max(values[j - 2 : j + 3]):
                continue
            i, last = last, j
            if i is None or not 5 <= j - i <= 35:
                continue
            # The first 40-bar window may already contain both pivots.
            t = max(39, j + 2)
            if j < 30 or t > len(bars) or (j < 37 and len(bars) < 40):
                continue
            if j < 37 and any(
                values[x] > values[x + 1] and values[x] == max(values[x - 2 : x + 3])
                for x in range(j + 1, 38)
            ):
                continue
            forming = t == len(bars)
            if latest and len(bars) - 1 - t > 20:
                continue
            a, b = abs(values[i]), abs(values[j])
            if abs(a / b - 1) > 0.015:
                continue
            middle = max(range(i + 1, j), key=lambda k: bars[k].high if side == 1 else -bars[k].low)
            line = bars[middle].high if side == 1 else bars[middle].low
            if side * (line / b - 1) < 0.03:
                continue
            bound = min(a, b) if side == 1 else max(a, b)
            state = "forming" if forming else "detected"
            event = dict(
                kind=kind,
                points=[(bars[i].day, a), (bars[middle].day, line), (bars[j].day, b)],
                detected=None if forming else bars[t].day,
                boundary=bound,
                changed=bars[min(t, len(bars) - 1)].day,
            )
            for k in range(t, min(t + 11, len(bars))):
                price = bars[k].close
                if side * (price - bound) < 0:
                    state = "invalid"
                elif side * (price - line) > 0:
                    state = "confirmed"
                    for r in range(k + 1, min(k + 4, len(bars))):
                        if side * (bars[r].close - line) < 0:
                            state = "failed"
                            break
                        if bars[r].low <= line <= bars[r].high:
                            state = "retest"
                    event["confirmed"] = bars[k].day
                    if state != "confirmed":
                        event["changed"] = (
                            bars[r].day
                            if state == "failed"
                            else next(x.day for x in bars[k + 1 : k + 4] if x.low <= line <= x.high)
                        )
                    if not latest:
                        event.update(outcome(bars, k, index))
                elif k == t + 10:
                    state = "expired"
                else:
                    continue
                if state not in ("failed", "retest"):
                    event["changed"] = bars[k].day
                break
            event["state"] = state
            result.append(event)
    return sorted(result, key=lambda e: e["points"][2][0], reverse=True)


def outcome(bars, k, index):
    history = [b.value for b in bars[k - 19 : k + 1] if b.value is not None]
    entry = bars[k + 1].open if k + 1 < len(bars) else None
    returns = {}
    for h in (5, 10, 20):
        if entry and entry > 0 and k + h < len(bars):
            returns[str(h)] = bars[k + h].close / entry
    return dict(
        median_value=median(history) if len(history) == 20 else None,
        market=index.get(bars[k].day),
        returns=returns,
        followed3=k + 3 < len(bars),
    )


def regimes(rows):
    return {
        row["date"]: ("up" if row["price"] >= rows[i - 20]["price"] else "down")
        for i, row in enumerate(rows)
        if i >= 20
    }
