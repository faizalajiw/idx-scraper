from .double_patterns import outcome


def setup(bars, t):
    base, tip = bars[t - 10], bars[t - 5]
    move = tip.close - base.close
    if base.close <= 0 or abs(move) < base.close * 0.08:
        return None
    sign = 1 if move > 0 else -1
    pole, channel = bars[t - 9 : t - 4], bars[t - 4 : t + 1]
    if any(not bar.volume or bar.volume <= 0 for bar in pole + channel):
        return None
    volume = sum(bar.volume for bar in channel) / 5
    if volume >= sum(bar.volume for bar in pole) / 5:
        return None
    if any(sign * (bar.close - tip.close) > 0 for bar in pole + channel):
        return None
    limit = tip.close - move / 2
    if any(sign * ((bar.low if sign > 0 else bar.high) - limit) < 0 for bar in channel):
        return None
    dh = sum((i - 2) * bar.high for i, bar in enumerate(channel)) / 10
    dl = sum((i - 2) * bar.low for i, bar in enumerate(channel)) / 10
    pennant = dh < -1e-8 and dl > 1e-8
    if pennant:
        kind = "Bullish pennant" if sign > 0 else "Bearish pennant"
    else:
        kind = "Bull flag" if sign > 0 else "Bear flag"
        dh = dl = (dh + dl) / 2
        if dh * sign >= -1e-8:
            return None
    high = max(bar.high - i * dh for i, bar in enumerate(channel))
    low = min(bar.low - i * dl for i, bar in enumerate(channel))
    width = high - low
    if not 0 < width <= abs(move) / 2:
        return None
    if pennant and (4 * (dl - dh) < 0.15 * width or 5 * (dl - dh) >= width - 1e-8):
        return None
    event = dict(
        kind=kind,
        points=[(base.day, base.close), (tip.day, tip.close)],
        pole_pct=100 * move / base.close,
        start=channel[0].day,
        start_high=high,
        start_low=low,
        detected=bars[t].day,
        changed=bars[t].day,
        state="detected",
    )
    return event, sign, dh, dl, volume, limit


def flags(bars, *, latest=False, index=None):
    return pole_patterns(bars, latest=latest, index=index)[0]


def pole_patterns(bars, *, latest=False, index=None):
    flag_events = []
    pennants = []
    last = {}
    for t in range(10, len(bars)):
        candidate = setup(bars, t)
        if not candidate:
            continue
        event, sign, dh, dl, volume, limit = candidate
        if t - last.get(sign, -10) <= 5:
            continue
        last[sign] = t
        if latest and t < len(bars) - 21:
            continue
        for k in range(t, min(t + 6, len(bars))):
            offset = k - t + 4
            high = event["start_high"] + offset * dh
            low = event["start_low"] + offset * dl
            if high <= low + 1e-8:
                event.update(state="expired", changed=bars[k].day)
                break
            event.update(high=high, low=low, end=bars[k].day)
            bar = bars[k]
            line, opposite = (high, low) if sign > 0 else (low, high)
            if sign * (bar.close - opposite) < -1e-8 or sign * (bar.close - limit) < -1e-8:
                event.update(state="invalid", changed=bar.day)
                break
            if sign * (bar.close - line) <= 1e-8:
                if k == t + 5:
                    event.update(state="expired", changed=bar.day)
                continue
            event["breakout_volume"] = (bar.volume or 0) / volume
            if event["breakout_volume"] <= 1:
                event.update(state="invalid", changed=bar.day)
                break
            event.update(
                state="confirmed",
                changed=bar.day,
                confirmed=bar.day,
                direction="up" if sign > 0 else "down",
            )
            for n, follow in enumerate(bars[k + 1 : k + 4], 1):
                if high + n * dh <= low + n * dl + 1e-8:
                    break
                projected = line + n * (dh if sign > 0 else dl)
                if sign * (follow.close - projected) < -1e-8:
                    event.update(state="failed", changed=follow.day)
                    break
                if event["state"] == "confirmed" and follow.low <= projected <= follow.high:
                    event.update(state="retest", changed=follow.day)
            if not latest:
                event.update(outcome(bars, k, index or {}))
                event["followed3"] = event["followed3"] and high + 3 * dh > low + 3 * dl + 1e-8
            break
        if dh == dl:
            flag_events.append(event)
        else:
            pennants.append(event)
    return flag_events[::-1], pennants[::-1]
