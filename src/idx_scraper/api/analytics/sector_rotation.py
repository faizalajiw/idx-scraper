from collections import defaultdict
from math import isfinite
from statistics import mean


def sector_rotation(stocks, histories, sessions):
    result = []
    for span in (5, 10, 20):
        dates = sessions[-(2 * span + 1) :]
        if len(dates) < 2 * span + 1:
            continue
        groups = defaultdict(list)
        previous, current = [], []
        for stock in stocks:
            if not stock.sector or not stock.sector.strip():
                continue
            window = histories.get(stock.code, [])[-len(dates) :]
            if len(window) != len(dates) or [b.day for b in window] != dates:
                continue
            prior = 100 * (window[span].close / window[0].close - 1)
            recent = 100 * (window[-1].close / window[span].close - 1)
            previous.append(prior)
            current.append(recent)
            flows = [b.net for b in window[1:]]
            flow = None
            if all(v is not None and isfinite(v) for v in flows):
                flow = (sum(flows[:span]), sum(flows[span:]))
            groups[stock.sector.strip()].append((prior, recent, flow))
        if not current:
            continue
        rows = []
        for sector, members in sorted(groups.items()):
            flows = [flow for _, _, flow in members if flow is not None]
            rows.append(
                dict(
                    sector=sector,
                    count=len(members),
                    previous=round(mean(p for p, _, _ in members), 5),
                    current=round(mean(r for _, r, _ in members), 5),
                    flow_count=len(flows),
                    previous_flow=round(sum(p for p, _ in flows)) if flows else None,
                    flow=round(sum(r for _, r in flows)) if flows else None,
                )
            )
        result.append(
            dict(
                span=span,
                start=dates[0],
                middle=dates[span],
                count=len(current),
                previous=round(mean(previous), 5),
                current=round(mean(current), 5),
                rows=rows,
            )
        )
    return result
