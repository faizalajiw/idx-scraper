"""Run only the Market Labs closing jobs for the configured exchange calendar."""

from contextlib import closing
from datetime import datetime, time, timedelta
from statistics import median

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from idx_scraper import db
from idx_scraper.api.database import get_cursor
from idx_scraper.cli.eod import WIB, _clear_api_cache, _eod_fresh_for, _simpan_eod_hari
from idx_scraper.client import IDXClient
from idx_scraper.health import expected_trading_date
from idx_scraper.jobs.backfill_index_eod_idx import backfill_index_eod_idx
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
    return bool(counts and current >= 0.9 * median(counts.values()))


def close_session():
    now = datetime.now(WIB)
    day = now.date()
    if not time(17, 45) <= now.time() < time(23) or expected_trading_date(now) != day:
        return
    refreshed = False
    if not stocks_complete(day):
        with closing(IDXClient()) as client, closing(get_storage_from_env()) as storage:
            print(f"EOD {day}: {_simpan_eod_hari(client, storage, day)} stocks imported")
        refreshed = True
    _, index_ready = _eod_fresh_for(day)
    if not index_ready:
        backfill_index_eod_idx(db.dsn())
        refreshed = True
    if refreshed:
        _clear_api_cache()
    if not stocks_complete(day):
        raise RuntimeError(f"Closing prices for {day} are incomplete; retry on the next trigger.")
    if not (snapshot_cone_p10.OUTPUT / f"{day}.csv").exists():
        snapshot_cone_p10.main()


if __name__ == "__main__":
    scheduler = BlockingScheduler(timezone=WIB, executors={"default": ThreadPoolExecutor(1)})
    for hour, minute in [(17, 45), (19, 0), (21, 30), (22, 45)]:
        scheduler.add_job(
            close_session, "cron", day_of_week="mon-fri", hour=hour, minute=minute, max_instances=1
        )
    scheduler.add_job(close_session, "date", run_date=datetime.now(WIB), misfire_grace_time=30)
    print("Market Labs EOD scheduler ready (WIB)")
    scheduler.start()
