"""Validated IDX annual calendars and immutable revision history."""

import calendar
import json
import logging
import sys
import time
from datetime import date

from . import db

_cache = {}
_refresh_at = 0.0


def validate(record):
    year = record["year"]
    dates = [date.fromisoformat(d) for d in record["dates"]]
    if dates != sorted(set(dates)) or not 5 <= len(dates) <= 40:
        raise ValueError("invalid number or order of holidays")
    counts = [
        sum(1 for week in calendar.monthcalendar(year, m) for day in week[:5] if day)
        for m in range(1, 13)
    ]
    for day in dates:
        if day.year != year or day.weekday() >= 5:
            raise ValueError("invalid holiday")
        counts[day.month - 1] -= 1
    if counts != record["sessions"] or sum(counts) != record["total"]:
        raise ValueError("session count mismatch")
    return dates


def save(conn, record):
    days = validate(record)
    conn.execute("""CREATE TABLE IF NOT EXISTS public.idx_calendar_history (
        revision bigserial PRIMARY KEY, year integer NOT NULL, days date[] NOT NULL,
        source text NOT NULL, sessions integer[] NOT NULL,
        checked_at timestamptz NOT NULL DEFAULT now())""")
    conn.execute("LOCK TABLE public.idx_calendar_history IN SHARE ROW EXCLUSIVE MODE")
    row = conn.execute(
        """SELECT days FROM public.idx_calendar_history
        WHERE year=%s ORDER BY revision DESC LIMIT 1""",
        (record["year"],),
    ).fetchone()
    if row and row[0] == days:
        return False
    conn.execute(
        """INSERT INTO public.idx_calendar_history(year,days,source,sessions)
        VALUES (%s,%s,%s,%s)""",
        (record["year"], days, record["source"], record["sessions"]),
    )
    return True


def holidays(defaults):
    global _cache, _refresh_at
    if not db.tersedia():
        return set(defaults)
    if time.monotonic() >= _refresh_at:
        _refresh_at = time.monotonic() + 60
        try:
            with db.connect(timeout=2, options="-c statement_timeout=2000") as conn:
                rows = conn.execute("""SELECT DISTINCT ON (year) year, days
                    FROM public.idx_calendar_history ORDER BY year, revision DESC""")
                _cache = dict(rows.fetchall())
        except db.psycopg.Error as exc:
            logging.warning("Calendar cache retained (%s)", type(exc).__name__)
    current = _cache
    return {d for d in defaults if d.year not in current}.union(*current.values())


if __name__ == "__main__":
    record = json.load(sys.stdin)
    with db.connect(autocommit=False) as conn:
        changed = save(conn, record)
    sys.stdout.write("changed" if changed else "unchanged")
