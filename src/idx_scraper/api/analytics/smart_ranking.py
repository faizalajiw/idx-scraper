from collections import defaultdict
from datetime import timedelta
from statistics import mean

from .chart_tools import activity
from .pattern_lab import confluence


def rank_stocks(stocks, histories):
    rows = []

    def add(category, metric, pattern=None, detail=None):
        rows.append(
            dict(
                category=category,
                code=stock.code,
                sector=stock.sector,
                name=stock.name,
                metric=metric,
                pattern=pattern,
                detail=detail,
            )
        )

    for stock in stocks:
        bars = histories.get(stock.code, [])
        if len(bars) < 21:
            continue
        price = bars[-1].close
        momentum = 100 * (price / bars[-21].close - 1)
        if momentum > 0:
            add("momentum", momentum)
        if stock.flow == "akumulasi" and stock.net and stock.net > 0:
            add("flow", stock.net)
        resistance = max(bar.high for bar in bars[-21:-1])
        gap = 100 * (resistance - price) / resistance
        if 0 <= gap <= 3:
            add("breakout", gap, detail=resistance)
        if stock.discount and stock.discount > 0 and stock.roe_pct and stock.roe_pct > 0:
            add("value", stock.discount, stock.ratio_type, stock.roe_pct)
        if stock.confluence_scores:
            best = max(stock.confluence_scores, key=lambda key: (stock.confluence_scores[key], key))
            add("confluence", stock.confluence_scores[best], best)
        reversals = [
            event["kind"]
            for group in (
                stock.doubles,
                stock.shoulders,
                stock.triples,
                stock.roundings,
                stock.formations,
                stock.wedges,
            )
            for event in group
            if event["state"] in ("forming", "detected")
            and (
                event["kind"].endswith("bottom")
                or event["kind"]
                in ("Inverse head and shoulders", "Falling wedge", "Bullish Quasimodo")
            )
            and event["kind"] in stock.confluence_scores
        ]
        if reversals:
            best = max(reversals, key=stock.confluence_scores.get)
            add("reversal", stock.confluence_scores[best], best)
    return sorted(
        rows,
        key=lambda r: (
            r["category"],
            r["metric"] if r["category"] == "breakout" else -r["metric"],
            r["code"],
        ),
    )


def calibrate(histories, signals, day):
    split = day - timedelta(days=29)
    groups = defaultdict(list)
    for code, collections in signals.items():
        bars = histories.get(code, [])
        positions = {bar.day: i for i, bar in enumerate(bars)}
        seen = set()
        for events in collections.values():
            for event in events:
                confirmed = event.get("confirmed")
                key = (event["kind"], confirmed)
                if confirmed not in positions or key in seen:
                    continue
                seen.add(key)
                i = positions[confirmed]
                if i + 5 >= len(bars) or not bars[i + 1].open or bars[i + 1].open <= 0:
                    continue
                prefix = bars[: i + 1]
                score = confluence({**event, "state": "confirmed"}, prefix, activity(prefix))
                if not score:
                    continue
                bucket = min(80, score["score"] // 20 * 20)
                for horizon in (5, 10, 20):
                    if i + horizon >= len(bars):
                        continue
                    end = bars[i + horizon]
                    if confirmed < split <= end.day:
                        continue
                    net = round(100 * (end.close / bars[i + 1].open - 1) - 0.4, 10)
                    groups[horizon, score["side"], bucket, confirmed >= split].append((code, net))
    return [
        dict(
            bars=h,
            side=side,
            bucket=bucket,
            test=test,
            n=len(values),
            stocks=len({code for code, _ in values}),
            wins=sum(v > 0 for _, v in values),
            mean=mean(v for _, v in values),
        )
        for (h, side, bucket, test), values in sorted(groups.items())
    ]
