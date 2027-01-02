"""Irisan valuasi relatif dengan pullback Fibonacci pada harga EOD."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from math import isfinite, prod
from statistics import median
from typing import NamedTuple

from psycopg.rows import tuple_row

from ...coerce import as_float
from ...fundamentals import SOURCE_URL
from ...timeutil import WIB
from ..cache import research_cache_once
from ..database import get_cursor
from ..schemas.value_screen import IntradayQuote, ResearchStock, ValueScreenResponse, ValueScreenRow
from .breakout_confirmation import breakout_evaluator
from .chart_tools import activity, activity_history, close_scenario, detect, patterns, projection
from .cups import cups
from .double_patterns import doubles, regimes
from .false_breakout import false_breakout_evaluator
from .flags import pole_patterns
from .formations import formations
from .pattern_backtest import simulate
from .pattern_lab import LIVE, confluence, market_regimes, research_panel
from .rectangles import rectangles
from .rounding import roundings
from .sector_rotation import sector_rotation
from .shoulders import shoulders
from .smart_ranking import calibrate, rank_stocks
from .triangles import line_patterns
from .triples import triples

PRICE_LOOKBACK = timedelta(days=180)
REPORT_MAX_AGE = timedelta(days=185)
SNAPSHOT_MAX_AGE = timedelta(days=75)
SWING_SIDE = 3
MIN_INDUSTRY_MEMBERS = 3
LIQUIDITY_SESSIONS = 20


class PriceBar(NamedTuple):
    day: date
    high: float
    low: float
    close: float
    open: float | None = None
    volume: float | None = None
    value: float | None = None
    net: float | None = None


class Pullback(NamedTuple):
    fib_low: float
    fib_high: float
    swing_low_date: date
    swing_high_date: date


def _swing(bars: list[PriceBar], lookback: int) -> tuple[PriceBar, PriceBar] | None:
    bars = bars[-lookback:]
    if len(bars) < 20:
        return None

    lows: list[int] = []
    highs: list[int] = []
    for i in range(SWING_SIDE, len(bars) - SWING_SIDE):
        bar = bars[i]
        if (
            bar.low < bars[i + 1].low
            and all(bar.low < bars[j].low for j in range(i + 2, i + SWING_SIDE + 1))
            and all(bar.low <= bars[j].low for j in range(i - SWING_SIDE, i))
        ):
            lows.append(i)
        if (
            bar.high > bars[i + 1].high
            and all(bar.high > bars[j].high for j in range(i + 2, i + SWING_SIDE + 1))
            and all(bar.high >= bars[j].high for j in range(i - SWING_SIDE, i))
        ):
            highs.append(i)
    if not highs:
        return None

    peak = highs[-1]
    base = next((i for i in reversed(lows) if i < peak), None)
    if base is None:
        return None
    previous_peak = next((i for i in reversed(highs) if i < base), None)
    if previous_peak is None:
        return None
    previous_base = next((i for i in reversed(lows) if i < previous_peak), None)
    if previous_base is None:
        return None

    low, high = bars[base].low, bars[peak].high
    if low <= bars[previous_base].low or high <= bars[previous_peak].high or high <= low:
        return None
    if any(b.low < low or b.high > high for b in bars[base:]):
        return None

    return bars[base], bars[peak]


def _zone(bars: list[PriceBar], lookback: int, band: str) -> dict:
    swing = _swing(bars, lookback)
    if not swing:
        return {}
    base, peak = swing
    span = peak.high - base.low
    close = bars[-1].close
    levels = {str(p): peak.high - p / 100 * span for p in (0, 23.6, 38.2, 50, 61.8, 78.6, 100)}
    upper, lower = (levels[key] for key in band.split("-"))
    return dict(
        levels=levels,
        fib_low=lower,
        fib_high=upper,
        swing_low_date=base.day,
        swing_high_date=peak.day,
        retracement=100 * (peak.high - close) / span,
        distance=100 * min(abs(close - lower), abs(close - upper)) / close,
        position="below" if close < lower else "above" if close > upper else "inside",
    )


def fibonacci_pullback(bars: list[PriceBar]) -> Pullback | None:
    zone = _zone(bars, 90, "61.8-78.6")
    if zone.get("position") == "inside":
        return Pullback(*(zone[k] for k in Pullback._fields))
    return None


def _load_prices(
    cur, day: date, codes: list[str], actions: dict, lookback=PRICE_LOOKBACK
) -> dict[str, list[PriceBar]]:
    if not codes:
        return {}
    histories: dict[str, list[PriceBar]] = defaultdict(list)
    with cur.connection.cursor(row_factory=tuple_row) as prices:
        prices.execute(
            """
            select requested.code, p.trade_date, p.high::float8, p.low::float8,
                   p.close::float8, p.volume, p.open::float8, p.value::float8,
                   (p.foreign_net * p.close)::float8
            from unnest(%s::text[]) as requested(code)
            cross join lateral (
                select distinct on (trade_date) trade_date, high, low, close, volume,
                       open, value, foreign_net
                from research.prices_pit
                where code = requested.code and trade_date between %s and %s
                order by trade_date, knowledge_date desc
            ) p
            """,
            (list(dict.fromkeys(codes)), day - lookback, day),
            binary=True,
        )
        for code, trade_date, high, low, close, volume, opening, value, net in prices:
            if (
                high is None
                or low is None
                or close is None
                or not 0 < low <= close <= high
                or not isfinite(high)
                or not volume
                or volume < 0
            ):
                continue
            adjustments = actions.get(code)
            factor = (
                prod(ratio for ex_date, ratio in adjustments if ex_date > trade_date)
                if adjustments
                else 1
            )
            histories[code].append(
                PriceBar(
                    trade_date,
                    high / factor,
                    low / factor,
                    close / factor,
                    opening / factor if opening else None,
                    float(volume) * factor,
                    value,
                    net,
                )
            )
    for bars in histories.values():
        bars.sort(key=lambda bar: bar.day)
    return histories


def _empty(day: date | None, snapshot: date | None = None) -> ValueScreenResponse:
    return ValueScreenResponse(
        price_date=day,
        fundamentals_date=snapshot,
        fundamentals_source=SOURCE_URL,
        stock_count=0,
        comparable_count=0,
        sectors=[],
        rows=[],
    )


def _median_value_20(history: list[PriceBar], sessions: list[date]) -> float | None:
    window = history[-LIQUIDITY_SESSIONS:]
    if len(sessions) != LIQUIDITY_SESSIONS or [bar.day for bar in window] != sessions:
        return None
    values = [bar.value for bar in window if bar.value is not None]
    if len(values) != LIQUIDITY_SESSIONS or any(not isfinite(v) or v <= 0 for v in values):
        return None
    return median(values)


def _screen(day: date, snapshot: date, lookback: int, band: str) -> ValueScreenResponse:
    with get_cursor() as cur:
        cur.execute(
            """
            select p.code, p.close, p.prev_close, p.value, coalesce(f.name,p.name,p.code) as name,
                   f.sector, f.industry, f.is_bank,
                   f.report_date, f.eps_ttm, f.book_per_share, f.roe_pct
            from research.latest_pit p
            left join research.idx_fundamentals f on f.code = p.code and f.snapshot_date = %s
            where p.trade_date = %s and p.close > 0 and p.volume > 0
            """,
            (snapshot, day),
        )
        stocks = cur.fetchall()

        cur.execute(
            """
            select code, ex_date, ratio from research.corporate_actions
            where ex_date between %s and %s
              and action_type in ('split', 'reverse_split', 'bonus', 'rights')
            """,
            (day - PRICE_LOOKBACK, day),
        )
        actions = defaultdict(list)
        changed_basis: set[str] = set()
        unknown_adjustment: set[str] = set()
        for row in cur.fetchall():
            code = row["code"]
            ratio = as_float(row["ratio"])
            if row["ex_date"] > snapshot:
                changed_basis.add(code)
            if ratio is None or ratio <= 0:
                unknown_adjustment.add(code)
            else:
                actions[code].append((row["ex_date"], ratio))

        groups: dict[tuple[str, str, str], list[float]] = defaultdict(list)
        metrics = {}
        for row in stocks:
            report, code = row["report_date"], row["code"]
            valid = (
                report
                and timedelta(0) <= day - report <= REPORT_MAX_AGE
                and code not in changed_basis
            )
            close = float(row["close"])
            eps, book = row["eps_ttm"], row["book_per_share"]
            per = close / float(eps) if valid and eps and eps > 0 else None
            pbv = close / float(book) if valid and book and book > 0 else None
            ratio_type = "PBV" if row["is_bank"] else "PER"
            ratio = pbv if row["is_bank"] else per
            key = (row["sector"] or "", row["industry"] or "", ratio_type)
            metrics[code] = (key, per, pbv, ratio, row["roe_pct"] if valid else None)
            if ratio is not None and key[0] and key[1]:
                groups[key].append(ratio)

        medians = {
            key: median(ratios)
            for key, ratios in groups.items()
            if len(ratios) >= MIN_INDUSTRY_MEMBERS
        }
        codes = sorted(metrics.keys() - unknown_adjustment)
        histories = (
            research_cache_once(
                f"value-history:{day}:{snapshot}",
                lambda: _load_prices(cur, day, codes, actions),
            )
            or {}
        )

    all_sessions = sorted({bar.day for history in histories.values() for bar in history})
    sessions = all_sessions[-LIQUIDITY_SESSIONS:]
    breakout = breakout_evaluator(
        histories, {row["code"]: (row["sector"] or "").strip() for row in stocks}, all_sessions
    )
    false_break = false_breakout_evaluator(histories)
    matches = []
    universe = []
    for row in stocks:
        code, close = row["code"], float(row["close"])
        key, per, pbv, ratio, roe = metrics[code]
        benchmark = medians.get(key)
        discount = valuation = None
        if benchmark and ratio is not None:
            discount = (1 - ratio / benchmark) * 100
            valuation = (
                "cheap" if ratio < benchmark else "expensive" if ratio > benchmark else "fair"
            )
        history = histories.get(code, [])
        if history and history[-1].day != day:
            history = []
        recent = history[-20:] if len(history) >= 20 else []
        prev = as_float(row["prev_close"])
        signals = activity(history)
        pairs = doubles(history, latest=True)
        boxes = rectangles(history, latest=True)[:1]
        flags, pennants = pole_patterns(history, latest=True)
        latest_pennants = {}
        for pennant in pennants:
            latest_pennants.setdefault(pennant["kind"], pennant)
        latest_flags = {}
        for flag in flags:
            latest_flags.setdefault(flag["kind"], flag)
        latest_formations = {}
        for pattern in formations(history, latest=True):
            latest_formations.setdefault(pattern["kind"], pattern)
        latest_roundings = {}
        for rounding in roundings(history, latest=True):
            latest_roundings.setdefault(rounding["kind"], rounding)
        latest_triples = {}
        for triple in triples(history, latest=True):
            latest_triples.setdefault(triple["kind"], triple)
        latest_cups = {}
        for cup in cups(history, latest=True):
            latest_cups.setdefault(cup["kind"], cup)
        latest_shoulders = {}
        for pattern in shoulders(history, latest=True):
            latest_shoulders.setdefault(pattern["kind"], pattern)
        triangles, wedges, channels, broadenings = line_patterns(history, latest=True)
        latest_channels = {}
        for channel in channels:
            latest_channels.setdefault(channel["kind"], channel)
        latest_wedges = {}
        for wedge in wedges:
            latest_wedges.setdefault(wedge["kind"], wedge)
        latest_triangles = {}
        for triangle in triangles:
            latest_triangles.setdefault(triangle["kind"], triangle)
        tags = [event["label"] for event in detect(history)] + patterns(history)
        if boxes and boxes[0]["state"] in ("detected", "confirmed", "retest"):
            tags.append("Rectangle")
        tags.extend(
            name
            for name, event in (
                latest_triangles
                | latest_wedges
                | latest_channels
                | {event["kind"]: event for event in broadenings[:1]}
                | latest_shoulders
                | latest_flags
                | latest_pennants
                | latest_cups
                | latest_triples
                | latest_roundings
                | latest_formations
            ).items()
            if event["state"] in ("detected", "confirmed", "retest")
        )
        latest_pairs = {}
        for pair in pairs:
            latest_pairs.setdefault(pair["kind"], pair)
        tags.extend(
            name
            for name, pair in latest_pairs.items()
            if pair["state"] in ("detected", "confirmed", "retest")
        )
        if (signals.get("value_ratio") or 0) >= 2:
            tags.append("Lonjakan nilai")
        checks = {
            "Valuasi murah": valuation == "cheap" if valuation else None,
            "Zona Fibonacci": None,
            "Sweep bawah": "Sweep bawah" in tags if len(history) >= 22 else None,
            "Akumulasi": signals.get("flow") == "akumulasi" if signals.get("flow") else None,
            "Volume > rata-rata": signals["volume_ratio"] > 1
            if signals.get("volume_ratio")
            else None,
        }
        zone = _zone(history, lookback, band)
        if zone:
            checks["Zona Fibonacci"] = zone["position"] == "inside"
        active = (
            latest_pairs
            | latest_triangles
            | latest_wedges
            | latest_channels
            | latest_shoulders
            | latest_flags
            | latest_pennants
            | latest_cups
            | latest_triples
            | latest_roundings
            | latest_formations
            | {e["kind"]: e for e in [*boxes, *broadenings[:1]]}
        )
        scores = {}
        for name, event in active.items():
            if (
                event["state"] in LIVE
                and (score := confluence(event, history, signals)) is not None
            ):
                scores[name] = score["score"]
        confirmations = {
            name: confirmation
            for name, event in active.items()
            if (confirmation := breakout(code, event)) is not None
        }
        false_breakouts = {
            name: finding
            for name, event in active.items()
            if (finding := false_break(code, event, confirmations.get(name))) is not None
        }
        stock = ResearchStock(
            breakout_confirmation=confirmations,
            false_breakout=false_breakouts,
            confluence_scores=scores,
            doubles=list(latest_pairs.values()),
            rectangles=boxes,
            triangles=list(latest_triangles.values()),
            wedges=list(latest_wedges.values()),
            channels=list(latest_channels.values()),
            broadenings=broadenings[:1],
            shoulders=list(latest_shoulders.values()),
            cups=list(latest_cups.values()),
            triples=list(latest_triples.values()),
            roundings=list(latest_roundings.values()),
            formations=list(latest_formations.values()),
            flags=list(latest_flags.values()),
            pennants=list(latest_pennants.values()),
            tags=tags,
            checks=checks,
            **signals,
            code=code,
            name=row["name"],
            sector=key[0],
            industry=key[1],
            close=close,
            change=close - prev if prev and prev > 0 else None,
            percent=(close / prev - 1) * 100 if prev and prev > 0 else None,
            value=row["value"],
            median_value_20=_median_value_20(history, sessions),
            ratio_type=key[2],
            ratio=ratio,
            per=per,
            pbv=pbv,
            industry_median=benchmark,
            discount=discount,
            valuation=valuation,
            roe_pct=roe,
            report_date=row["report_date"],
            support=min((b.low for b in recent), default=None),
            resistance=max((b.high for b in recent), default=None),
            **zone,
        )
        universe.append(stock)
        if valuation == "cheap" and stock.position == "inside":
            matches.append(ValueScreenRow(**stock.model_dump()))
    matches.sort(key=lambda row: (row.ratio / row.industry_median, row.code))
    return ValueScreenResponse(
        price_date=day,
        fundamentals_date=snapshot,
        fundamentals_source=SOURCE_URL,
        stock_count=len(stocks),
        comparable_count=sum(s.valuation is not None for s in universe),
        sectors=sorted({s.sector for s in universe if s.sector}),
        rows=matches,
        universe=universe,
        rotation=sector_rotation(universe, histories, all_sessions)
        if all_sessions and all_sessions[-1] == day
        else [],
    )


def get_value_screen(lookback: int = 90, band: str = "61.8-78.6") -> ValueScreenResponse:
    with get_cursor() as cur:
        cur.execute("select max(trade_date) as day from research.prices_pit")
        day = cur.fetchone()["day"]
        cur.execute("select to_regclass('research.idx_fundamentals') as fundamentals")
        if day is None or cur.fetchone()["fundamentals"] is None:
            return _empty(day)

        cur.execute(
            """
            select snapshot_date, imported_at from research.idx_fundamentals
            where snapshot_date <= %s
            order by snapshot_date desc, imported_at desc limit 1
            """,
            (day,),
        )
        snapshot = cur.fetchone()

    if snapshot is None:
        return _empty(day)
    period = snapshot["snapshot_date"]
    if day - period > SNAPSHOT_MAX_AGE:
        return _empty(day, period)
    key = f"value-screen:{day}:{period}:{snapshot['imported_at'].isoformat()}"
    result = research_cache_once(
        f"{key}:{lookback}:{band}", lambda: _screen(day, period, lookback, band)
    ) or _empty(day, period)
    from ...intraday_latest import read_latest

    intraday = read_latest() if day < datetime.now(WIB).date() else {}
    return result.model_copy(
        update={"intraday": {code: IntradayQuote(**quote) for code, quote in intraday.items()}}
    )


def _adjusted_pattern_bars(cur, code, day, span):
    cur.execute(
        """select ex_date, ratio from research.corporate_actions
        where code=%s and ex_date between %s and %s
        and action_type in ('split','reverse_split','bonus','rights')""",
        (code, day - span, day),
    )
    actions = []
    for event in cur.fetchall():
        ratio = as_float(event["ratio"])
        if not ratio or ratio <= 0:
            return []
        actions.append((event["ex_date"], ratio))
    return _load_prices(cur, day, [code], {code: actions}, span).get(code, [])


def chart_research(code, day, horizon):
    span = timedelta(days=850)
    with get_cursor() as cur:
        bars = _adjusted_pattern_bars(cur, code, day, span)
        if not bars or bars[-1].day != day:
            return None
        cur.execute(
            """select date, close::float8 as price from index_summary_daily
            where code='COMPOSITE' and date between %s and %s and close>0
            and extract(isodow from date)<=5 order by date""",
            (day - span, day),
        )
        index_rows = cur.fetchall()
        market = regimes(index_rows)
    recent = [bar for bar in bars if bar.day >= day - PRICE_LOOKBACK]
    events = [
        event
        for i in range(max(22, len(recent) - 29), len(recent) + 1)
        for event in detect(recent[i - 22 : i])
    ]
    history = pattern_history(bars, market)
    return dict(
        code=code,
        date=day,
        events=events,
        **history,
        pattern_lab=research_panel(
            bars, history, market_regimes(index_rows), activity(bars), pattern_history
        ),
        activity=activity_history(bars),
        scenario=close_scenario(bars),
        projection=projection([b.close for b in bars], horizon),
    )


def pattern_alert_history(code, day):
    with get_cursor() as cur:
        bars = _adjusted_pattern_bars(cur, code, day, PRICE_LOOKBACK)
    if not bars or bars[-1].day != day:
        return dict(code=code, date=day, available=False, rows=[])
    start = bars[-30:][0].day
    rows = []
    seen = set()
    for events in pattern_history(bars, {}).values():
        for event in events:
            detected = event.get("detected")
            confirmed = event.get("confirmed")
            if not any(d is not None and start <= d <= day for d in (detected, confirmed)):
                continue
            key = (event["kind"], detected, confirmed, tuple(map(tuple, event["points"])))
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                dict(
                    kind=event["kind"],
                    status=event["state"],
                    detected=detected,
                    confirmed=confirmed,
                    changed=event["changed"],
                )
            )
    rows.sort(key=lambda r: (r["changed"], r["detected"] or start, r["kind"]), reverse=True)
    return dict(code=code, date=day, start=start, available=True, rows=rows)


def pattern_history(bars, market):
    flags, pennants = pole_patterns(bars, index=market)
    triangles, wedges, channels, broadenings = line_patterns(bars, index=market)
    return dict(
        doubles=doubles(bars, index=market),
        rectangles=rectangles(bars, index=market),
        triangles=triangles,
        wedges=wedges,
        channels=channels,
        broadenings=broadenings,
        shoulders=shoulders(bars, index=market),
        cups=cups(bars, index=market),
        triples=triples(bars, index=market),
        roundings=roundings(bars, index=market),
        formations=formations(bars, index=market),
        flags=flags,
        pennants=pennants,
    )


def performance(histories, start):
    groups = defaultdict(list)
    for code, history in histories:
        for events in history.values():
            for event in events:
                if not event.get("confirmed") or event["confirmed"] < start:
                    continue
                for h, ratio in event.get("returns", {}).items():
                    if ratio > 0 and isfinite(ratio):
                        groups[int(h), event["kind"]].append(
                            (code, round((ratio - 1) * 100 - 0.4, 10))
                        )
    rows = []
    for (bars, kind), samples in groups.items():
        values = [v for _, v in samples]
        rows.append(
            dict(
                bars=bars,
                kind=kind,
                n=len(values),
                stocks=len({c for c, _ in samples}),
                wins=sum(v > 0 for v in values),
                mean=sum(values) / len(values),
            )
        )
    return rows


def active_pattern_histories(screen):
    day = screen.price_date
    codes = [row.code for row in screen.universe]

    def load():
        with get_cursor() as cur:
            cur.execute(
                """select code, ex_date, ratio from research.corporate_actions
                where ex_date between %s and %s and action_type in ('split','reverse_split','bonus','rights')""",
                (day - PRICE_LOOKBACK, day),
            )
            actions = defaultdict(list)
            excluded = set()
            for row in cur.fetchall():
                ratio = as_float(row["ratio"])
                if not ratio or ratio <= 0:
                    excluded.add(row["code"])
                else:
                    actions[row["code"]].append((row["ex_date"], ratio))
            return _load_prices(cur, day, [c for c in codes if c not in excluded], actions)

    histories = research_cache_once(f"value-history:{day}:{screen.fundamentals_date}", load) or {}
    return {c: histories[c] for c in codes if histories.get(c) and histories[c][-1].day == day}


def active_pattern_signals(screen, histories):
    start = screen.price_date - timedelta(days=89)
    return {
        code: {
            k: [e for e in events if e.get("confirmed") and e["confirmed"] >= start]
            for k, events in pattern_history(history, {}).items()
        }
        for code, history in histories.items()
    }


def cached_pattern_signals(screen, histories):
    return (
        research_cache_once(
            f"pattern-signals:{screen.price_date}:{screen.fundamentals_date}",
            lambda: active_pattern_signals(screen, histories),
            ttl=3600,
        )
        or {}
    )


def strength_periods(histories, index, day):
    sessions = sorted({bar.day for history in histories.values() for bar in history})
    if not sessions or sessions[-1] != day:
        return []
    periods = []
    for span in (5, 10, 20, 60):
        if len(sessions) <= span:
            break
        start = sessions[-span - 1]
        benchmark = None
        if index.get(start) and index.get(day):
            benchmark = round(100 * (index[day] / index[start] - 1), 5)
        returns = {
            code: round(100 * (bars[-1].close / bars[-span - 1].close - 1), 5)
            for code, bars in histories.items()
            if len(bars) > span and bars[-1].day == day and bars[-span - 1].day == start
        }
        periods.append(dict(span=span, start=start, ihsg=benchmark, returns=returns))
    return periods


def relative_strength(screen):
    day = screen.price_date
    histories = active_pattern_histories(screen)
    with get_cursor() as cur:
        cur.execute(
            """select date, close::float8 as price from index_summary_daily
            where code='COMPOSITE' and date between %s and %s and close>0""",
            (day - PRICE_LOOKBACK, day),
        )
        index = {row["date"]: row["price"] for row in cur.fetchall()}
    return dict(date=day, periods=strength_periods(histories, index, day))


def smart_ranking(screen):
    day = screen.price_date
    histories = active_pattern_histories(screen)
    return dict(
        date=day,
        start=day - timedelta(days=89),
        split=day - timedelta(days=44),
        stocks=len(histories),
        rows=rank_stocks(screen.universe, histories),
        calibration=calibrate(histories, cached_pattern_signals(screen, histories), day),
    )


def pattern_ranking(screen):
    day = screen.price_date
    start = day - timedelta(days=89)
    histories = active_pattern_histories(screen)
    rows = performance(cached_pattern_signals(screen, histories).items(), start)
    return dict(date=day, start=start, stocks=len(histories), rows=rows)


def pattern_backtest(screen, kind, **settings):
    day = screen.price_date
    start = day - timedelta(days=89)
    histories = active_pattern_histories(screen)
    signals = {
        (code, event["confirmed"])
        for code, groups in cached_pattern_signals(screen, histories).items()
        if code in histories
        for events in groups.values()
        for event in events
        if event["kind"] == kind
    }
    with get_cursor() as cur:
        cur.execute(
            """select date, close::float8 as price from index_summary_daily
            where code='COMPOSITE' and date between %s and %s and close>0
            order by date""",
            (start, day),
        )
        index = {row["date"]: row["price"] for row in cur.fetchall()}
    return dict(
        date=day,
        start=start,
        stocks=len(histories),
        signals=len(signals),
        **simulate(histories, signals, index, **settings),
    )
