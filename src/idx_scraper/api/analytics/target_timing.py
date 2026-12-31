"""Replay relative stop/target distances over the remaining Top Picks sessions."""

from collections import defaultdict
from decimal import Decimal
from math import ceil

from ..database import get_cursor

MIN_WINDOWS = 100
MIN_HITS = 20


def estimate(row: dict, as_of: str, sessions: list[str], bars: dict, actions: list) -> dict | None:
    remaining = row["missing_sessions"]
    if (
        not remaining
        or remaining != sorted(set(remaining))
        or remaining[0] <= as_of
        or remaining[-1] != row["last_session"]
        or as_of not in bars
    ):
        return None
    current = bars[as_of]["close"]
    stop, target = Decimal(row["stop"]), Decimal(row["target"])
    if not 0 < stop < current < target:
        return None

    history = [day for day in sessions if day < row["day"]]
    hits = []
    samples = 0
    for i in range(len(history) - len(remaining)):
        dates = history[i : i + len(remaining) + 1]
        if any(day not in bars for day in dates):
            continue
        if any(dates[0] < ex <= dates[-1] for ex in actions):
            continue
        samples += 1
        base = bars[dates[0]]["close"]
        for offset, day in enumerate(dates[1:]):
            # The trial counts a stop first when both levels occur on the same bar.
            if bars[day]["low"] * current <= stop * base:
                break
            if bars[day]["high"] * current >= target * base:
                hits.append(offset)
                break

    result: dict[str, int | str] = {"as_of": as_of, "samples": samples, "hits": len(hits)}
    if samples >= MIN_WINDOWS and len(hits) >= MIN_HITS:
        hits.sort()
        for key, quantile in (("start", 0.25), ("median", 0.5), ("end", 0.75)):
            result[key] = remaining[hits[ceil(quantile * len(hits)) - 1]]
    return result


def add_target_timing(snapshot: dict) -> dict:
    active = [r for r in snapshot["rows"] if r["status"] == "filled_waiting_for_sessions"]
    if not active or not snapshot["market_sessions"]:
        return snapshot
    as_of = max(snapshot["market_sessions"])
    codes = sorted({r["code"] for r in active})
    bars = defaultdict(dict)
    actions = defaultdict(list)
    with get_cursor() as cur:
        cur.execute(
            """SELECT code, trade_date, high, low, close FROM research.latest_pit
               WHERE code = ANY(%s) AND trade_date <= %s AND volume > 0
                 AND high >= close AND close >= low AND low > 0 AND high < 'Infinity'""",
            (codes, as_of),
        )
        for bar in cur.fetchall():
            bars[bar["code"]][bar["trade_date"].isoformat()] = bar
        cur.execute(
            """SELECT DISTINCT trade_date FROM research.latest_pit
               WHERE trade_date <= %s ORDER BY trade_date""",
            (as_of,),
        )
        sessions = [r["trade_date"].isoformat() for r in cur.fetchall()]
        cur.execute(
            """SELECT code, ex_date FROM research.corporate_actions
               WHERE code = ANY(%s) AND ex_date <= %s
                 AND action_type IN ('split', 'reverse_split', 'bonus', 'rights')""",
            (codes, as_of),
        )
        for action in cur.fetchall():
            actions[action["code"]].append(action["ex_date"].isoformat())
    for row in active:
        code = row["code"]
        row["target_timing"] = estimate(row, as_of, sessions, bars[code], actions[code])
    return snapshot
