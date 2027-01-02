from collections import Counter
from statistics import mean


def exit_trade(window, stop_pct, reward_risk):
    entry = window[0].open
    stop = entry * (1 - stop_pct / 100)
    target = entry * (1 + stop_pct * reward_risk / 100)
    for holding, bar in enumerate(window, 1):
        if bar.open is not None:
            if bar.open <= stop:
                return bar.day, bar.open, holding, "stop"
            if bar.open >= target:
                return bar.day, bar.open, holding, "target"
        if bar.low <= stop:
            return bar.day, stop, holding, "stop"
        if bar.high >= target:
            return bar.day, target, holding, "target"
    last = window[-1]
    return last.day, last.close, len(window), "time"


def simulate(histories, signals, index, *, bars, stop, reward, cost, capital):
    candidates = []
    for code, confirmed in signals:
        history = histories[code]
        window = [b for b in history if b.day > confirmed][:bars]
        if len(window) == bars and window[0].open and window[0].open > 0:
            candidates.append((window[0].day, code, window))

    equity = peak = capital
    drawdown = 0.0
    benchmark = matched_equity = capital
    matched = 0
    trades = []
    skipped = 0
    reasons = Counter()
    for entry_day, code, window in sorted(candidates, key=lambda row: row[:2]):
        if trades and entry_day <= trades[-1]["exit"]:
            skipped += 1
            continue
        day, price, holding, reason = exit_trade(window, stop, reward)
        net = max(-1, price / window[0].open - 1 - cost / 100)
        equity *= 1 + net
        if entry_day in index and day in index:
            matched += 1
            matched_equity *= 1 + net
            benchmark *= index[day] / index[entry_day]
        peak = max(peak, equity)
        drawdown = max(drawdown, (1 - equity / peak) * 100)
        reasons[reason] += 1
        trades.append(
            dict(
                code=code,
                entry=entry_day,
                exit=day,
                holding=holding,
                reason=reason,
                net=net * 100,
                equity=equity,
                ihsg=benchmark,
            )
        )
        if equity == 0:
            break
    returns = [t["net"] for t in trades]
    gains = sum(v for v in returns if v > 0)
    losses = -sum(v for v in returns if v < 0)
    return dict(
        trades=trades,
        skipped=skipped,
        reasons=dict(reasons),
        capital=capital,
        equity=equity,
        drawdown=drawdown,
        ihsg=benchmark if matched else None,
        matched_equity=matched_equity if matched else None,
        matched=matched,
        win_rate=100 * sum(v > 0 for v in returns) / len(trades) if trades else None,
        expectancy=mean(returns) if trades else None,
        holding=mean(t["holding"] for t in trades) if trades else None,
        profit_factor=gains / losses if losses else None,
    )
