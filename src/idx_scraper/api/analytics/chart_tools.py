from __future__ import annotations

from statistics import mean, stdev

import numpy as np

from ...research.recommend.rencana import entry_plan
from ...smart_money import verdict


def detect(bars):
    if len(bars) < 22:
        return []
    previous, current = bars[-2:]
    window = bars[-21:-1]
    low = min(b.low for b in window)
    high = max(b.high for b in window)
    old_low = min(b.low for b in bars[-22:-2])
    old_high = max(b.high for b in bars[-22:-2])
    events = []

    def mark(label, side, level, end=None):
        events.append(dict(label=label, side=side, level=level, end=end, date=current.day))

    if current.low < low < current.close:
        mark("Sweep bawah", 1, low)
    if current.high > high > current.close:
        mark("Sweep atas", -1, high)
    if previous.close > old_high > current.close:
        mark("Bull trap", -1, old_high)
    if previous.close < old_low < current.close:
        mark("Bear trap", 1, old_low)
    if abs(current.high / high - 1) <= 0.002:
        mark("Equal high", -1, high)
    if abs(current.low / low - 1) <= 0.002:
        mark("Equal low", 1, low)
    if current.low > bars[-3].high:
        mark("FVG naik", 1, bars[-3].high, current.low)
    if current.high < bars[-3].low:
        mark("FVG turun", -1, current.high, bars[-3].low)
    side = 1 if current.close > high else -1 if current.close < low else 0
    if side:
        trend = previous.close - window[0].close
        level = high if side > 0 else low
        mark(
            ("CHoCH" if trend * side < 0 else "BOS") + (" naik" if side > 0 else " turun"),
            side,
            level,
        )
        for b in reversed(window[-6:]):
            if b.open and (b.close - b.open) * side < 0:
                mark("Order block naik" if side > 0 else "Order block turun", side, b.low, b.high)
                break

    return events


def patterns(bars):
    if len(bars) < 40:
        return []
    window = bars[-40:]
    highs, lows = [], []
    for i in range(2, 38):
        group = window[i - 2 : i + 3]
        if window[i].high == max(b.high for b in group) and window[i].high > window[i + 1].high:
            highs.append((i, window[i].high))
        if window[i].low == min(b.low for b in group) and window[i].low < window[i + 1].low:
            lows.append((i, window[i].low))
    found = []
    for points, sign, label in [(highs, -1, "Double top"), (lows, 1, "Double bottom")]:
        if len(points) < 2:
            continue
        (i, a), (j, b) = points[-2:]
        if j - i >= 5 and j >= 30 and abs(a / b - 1) <= 0.015:
            excursion = max(
                (bar.high / b - 1 if sign > 0 else 1 - bar.low / b) for bar in window[i + 1 : j]
            )
            if excursion >= 0.03:
                found.append(label)
    if len(highs) >= 3 and len(lows) >= 3:

        def slope(points):
            (i, a), (_, mid), (j, b) = points[-3:]
            return (b / a - 1) / (j - i) if min(a, b) <= mid <= max(a, b) else None

        top, bottom = slope(highs), slope(lows)
        if top is not None and bottom is not None and top < bottom:
            if abs(top) <= 0.0005 and bottom > 0.001:
                found.append("Ascending triangle")
            if abs(bottom) <= 0.0005 and top < -0.001:
                found.append("Descending triangle")
            if top < bottom < -0.0005:
                found.append("Falling wedge")
    prior = window[-21:-1]
    ceiling = max(b.high for b in prior)
    if ceiling / min(b.low for b in prior) <= 1.1 and window[-1].close > ceiling:
        found.append("Breakout konsolidasi")
    return found


def _relative(bars, field):
    values = [getattr(b, field) for b in bars[-21:]]
    if len(values) == 21 and all(v is not None and v > 0 for v in values):
        return values[-1] / mean(values[:-1])
    return None


def activity_history(bars):
    history = []
    for i in range(max(0, len(bars) - 120), len(bars)):
        bar = bars[i]
        ratio = _relative(bars[max(0, i - 20) : i + 1], "value")
        history.append(
            dict(
                date=bar.day, net=bar.net, value_ratio=ratio, spike=ratio is not None and ratio >= 2
            )
        )
    return history


def close_scenario(bars):
    if len(bars) < 21:
        return None
    returns = [b.close / a.close - 1 for a, b in zip(bars[-21:-1], bars[-20:], strict=True)]
    plan = entry_plan(
        close=bars[-1].close,
        range_low_20=min(b.low for b in bars[-20:]),
        vol_daily=stdev(returns),
        signal=None,
        trend_up=None,
        rsi=None,
        bb_lower=None,
        dist_52w_pct=None,
        vol_ratio=None,
    )
    return {key: plan[key] for key in ("entry_ref", "stop", "target", "rr")} if plan else None


def activity(bars):
    if not bars:
        return {}
    rows = [
        dict(
            date=str(b.day),
            net_idr=b.net,
            value=b.value,
            close=b.close,
            high=b.high,
            low=b.low,
            volume=b.volume,
        )
        for b in bars[-10:]
    ]
    flow = verdict(rows, days=10)

    return dict(
        flow=None if flow["insufficient"] else flow["side"],
        net=flow["net_sum_idr"],
        share=flow["netval_pct"],
        volume_ratio=_relative(bars, "volume"),
        value_ratio=_relative(bars, "value"),
    )


def projection(prices, horizon):
    if len(prices) < 120 + horizon:
        return None
    returns = np.diff(np.log(np.asarray(prices, dtype=float)))
    rng = np.random.default_rng(42)
    paths = np.exp(rng.choice(returns[-252:], size=(1000, horizon)).cumsum(axis=1))
    bands = np.quantile(paths, [0.1, 0.5, 0.9], axis=0) * prices[-1]

    def analogues(end):
        # Only completed forward windows may contribute at a historical cutoff.
        candidates = np.arange(5, end - horizon + 1)
        deltas = np.lib.stride_tricks.sliding_window_view(returns, 5)
        distance = np.sum((deltas[candidates - 5] - deltas[end - 5]) ** 2, axis=1)
        nearest = candidates[np.argsort(distance)[:20]]
        return float(np.median([prices[i + horizon] / prices[i] - 1 for i in nearest]))

    hits = []
    for end in range(len(prices) - 1 - horizon, 60 + horizon, -horizon):
        predicted = analogues(end)
        if predicted:
            hits.append(np.sign(predicted) == np.sign(prices[end + horizon] - prices[end]))
    return dict(
        horizon=horizon,
        bands=bands.tolist(),
        similar_pct=analogues(len(returns)) * 100,
        tested=len(hits),
        hits=int(sum(hits)),
        base=prices[-1],
    )
