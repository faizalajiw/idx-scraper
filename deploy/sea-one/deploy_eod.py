"""Schedule latest intraday snapshots and closing jobs on exchange days."""

import json
from contextlib import closing
from datetime import datetime, time, timedelta
from math import isfinite
from statistics import median

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from idx_scraper import db
from idx_scraper.api.database import get_cursor
from idx_scraper.cli.eod import WIB, _clear_api_cache, _eod_fresh_for, _simpan_eod_hari
from idx_scraper.client import IDXClient
from idx_scraper.health import expected_trading_date
from idx_scraper.jobs.backfill_index_eod_idx import backfill_index_eod_idx
from idx_scraper.jobs.daily_report import write_daily_report
from idx_scraper.logging_setup import say
from idx_scraper.storage import get_storage_from_env
from scripts import snapshot_cone_p10


def stocks_complete(day):
    with get_cursor() as cursor:
        cursor.execute(
            """select trade_date, count(distinct code) as stocks
               from research.prices_pit where trade_date between %s and %s
               group by trade_date""",
            (day - timedelta(days=35), day),
        )
        counts = {row["trade_date"]: row["stocks"] for row in cursor.fetchall()}
    current = counts.pop(day, 0)
    return bool(counts and current >= 0.95 * median(counts.values()))


class ClosingClient(IDXClient):
    def fetch_stock_summary(self, date):
        rows = super().fetch_stock_summary(date, require_source_date=True)
        with get_cursor() as cur:
            cur.execute(
                "select count(distinct code) as total from research.prices_pit "
                "where trade_date=(select max(trade_date) from research.prices_pit "
                "where trade_date < %s)",
                (datetime.strptime(date, "%Y%m%d").date(),),
            )
            baseline = cur.fetchone()["total"]
        if not baseline or len(rows) < baseline * 0.95 or len({r.code for r in rows}) != len(rows):
            raise ValueError("Closing stock coverage incomplete or duplicated")
        if any(
            not r.code or r.close is None or not isfinite(r.close) or r.close <= 0 for r in rows
        ):
            raise ValueError("Closing contains invalid prices")
        return rows


def close_session():
    now = datetime.now(WIB)
    day = now.date()
    if not time(16, 30) <= now.time() < time(23) or expected_trading_date(now) != day:
        return
    with db.connect() as lock:
        if not lock.execute("select pg_try_advisory_lock(682401225)").fetchone()[0]:
            return
        try:
            _close_day(day)
        finally:
            lock.execute("select pg_advisory_unlock(682401225)")


def _close_day(day):
    refreshed = False
    if not stocks_complete(day):
        with closing(ClosingClient()) as client, closing(get_storage_from_env()) as storage:
            say(f"EOD {day}: {_simpan_eod_hari(client, storage, day)} stocks imported")
        refreshed = True
    _, index_ready = _eod_fresh_for(day)
    if not index_ready:
        backfill_index_eod_idx(db.dsn())
        refreshed = True
    if refreshed:
        _clear_api_cache()
    if not stocks_complete(day) or not _eod_fresh_for(day)[1]:
        raise RuntimeError(f"Closing prices for {day} are incomplete; retry on the next trigger.")
    if not (snapshot_cone_p10.OUTPUT / f"{day}.csv").exists():
        with get_cursor() as cur:
            cur.execute("select max(trade_date) as day from research.prices_pit")
            if cur.fetchone()["day"] != day:
                raise RuntimeError("P10 session differs from closing session")
        snapshot_cone_p10.main()
        if not (snapshot_cone_p10.OUTPUT / f"{day}.csv").exists():
            raise RuntimeError("P10 snapshot was not recorded")
    say(f"EOD {day}: stocks, index and P10 complete")
    from idx_scraper.jobs.momentum_monitor import run

    say("Momentum " + json.dumps(run(day), default=str))


def confluence_session():
    from idx_scraper.jobs.confluence_monitor import run

    say("Confluence " + json.dumps(run(), default=str))


def daily_report_session():
    path = write_daily_report(datetime.now(WIB), snapshot_cone_p10.OUTPUT)
    if path is not None:
        say(f"Daily report available at {path}")


if __name__ == "__main__":
    scheduler = BlockingScheduler(timezone=WIB, executors={"default": ThreadPoolExecutor(1)})
    for hour, minute in [(16, 30), (17, 0), (19, 0), (21, 0)]:
        scheduler.add_job(
            close_session, "cron", day_of_week="mon-fri", hour=hour, minute=minute, max_instances=1
        )
    for hour, minute in [(21, 20), (22, 20)]:
        scheduler.add_job(
            confluence_session,
            "cron",
            day_of_week="mon-fri",
            hour=hour,
            minute=minute,
            max_instances=1,
            misfire_grace_time=300,
        )
        scheduler.add_job(
            daily_report_session,
            "cron",
            day_of_week="mon-fri",
            hour=hour,
            minute=minute + 15,
            max_instances=1,
            misfire_grace_time=300,
        )
    scheduler.add_job(close_session, "date", run_date=datetime.now(WIB), misfire_grace_time=30)
    say("Market Labs EOD scheduler ready (WIB)")
    scheduler.start()
