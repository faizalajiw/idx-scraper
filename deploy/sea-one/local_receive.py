import json
import math
import sys
from contextlib import closing
from datetime import datetime, time, timedelta
from statistics import median

from idx_scraper import db
from idx_scraper.cli.eod import _simpan_eod_hari
from idx_scraper.health import expected_trading_date
from idx_scraper.models import EodStockRow, IndexQuote
from idx_scraper.storage import get_storage_from_env
from idx_scraper.timeutil import WIB


def validate(bundle, now):
    day = now.date()
    if bundle['session'] != day.isoformat() or expected_trading_date(now) != day:
        raise ValueError('Bundle must belong to today, an exchange trading day')
    if not time(17, 45) <= now.time().replace(tzinfo=None) < time(23):
        raise ValueError('Receive window is 17:45 to 23:00 WIB')
    captured = datetime.fromisoformat(bundle['captured_at'])
    if captured.tzinfo is None or not timedelta(0) <= now - captured <= timedelta(minutes=20):
        raise ValueError('Bundle timestamp is stale or in the future')
    rows = [EodStockRow.model_validate(row) for row in bundle['stocks']]
    codes = [r.code for r in rows]
    if len(codes) < 100 or len(codes) != len(set(codes)):
        raise ValueError('Incomplete or duplicate stock tickers')
    for row in rows:
        if row.date != day.strftime('%Y%m%d') or row.source != 'IDX':
            raise ValueError('Stock session or source mismatch')
        if row.close is None or not math.isfinite(row.close) or row.close <= 0:
            raise ValueError('Invalid stock close')
        if row.captured_at.astimezone(WIB).date() != day:
            raise ValueError('Stock timestamp mismatch')
    indices = [IndexQuote.model_validate(q) for q in bundle['indices']]
    comp = next(q for q in indices if q.code == 'COMPOSITE')
    if comp.source != 'IDX' or comp.current is None or not math.isfinite(comp.current) or comp.current <= 0:
        raise ValueError('Invalid COMPOSITE value')
    if comp.captured_at.astimezone(WIB).date() != day:
        raise ValueError('Index timestamp mismatch')
    if str((comp.metadata or {}).get('time', '')) < '16:00':
        raise ValueError('Index has not reached closing time')
    return day, rows, comp


def receive(bundle, dry_run):
    from scripts import snapshot_cone_p10

    day, rows, comp = validate(bundle, datetime.now(WIB))
    with db.connect() as lock, lock.cursor() as cur:
        cur.execute('select pg_try_advisory_lock(682401223)')
        if not cur.fetchone()[0]:
            raise RuntimeError('Another local transfer is running')
        cur.execute('select trade_date, count(distinct code) from research.prices_pit '
                    'where trade_date between %s and %s group by trade_date',
                    (day - timedelta(days=35), day))
        counts = dict(cur.fetchall())
        existing = counts.pop(day, 0)
        baseline = median(counts.values()) if counts else None
        if baseline is None or len(rows) < baseline * .9:
            raise ValueError(f'Stock coverage too low: {len(rows)}, baseline {baseline}')
        result = dict(session=str(day), stocks=len(rows), existing=existing,
                      baseline=baseline, composite=comp.current, dry_run=dry_run)
        if dry_run:
            print(json.dumps(result))
            return
        if existing < len(rows):
            class BundleClient:
                def fetch_stock_summary(self, date):
                    if date != day.strftime('%Y%m%d'):
                        raise ValueError('Session mismatch')
                    return rows

            with closing(get_storage_from_env()) as storage:
                imported = _simpan_eod_hari(BundleClient(), storage, day)
            if imported != len(rows):
                raise RuntimeError(f'Only {imported}/{len(rows)} stocks imported')
        with db.connect() as conn, conn.cursor() as index_cur:
            captured = datetime.combine(day, time(16), tzinfo=WIB)
            index_cur.execute(
                "insert into index_quotes (source,code,close,change,percent,current,captured_at,metadata) "
                "values ('IDX','COMPOSITE',%s,%s,%s,%s,%s,%s) "
                "on conflict (source,code,captured_at) do update set close=excluded.close, "
                "change=excluded.change,percent=excluded.percent,current=excluded.current,metadata=excluded.metadata",
                (comp.current, comp.change, comp.percent, comp.current, captured,
                 json.dumps(dict(src='idx-live', transport='local-tailscale', received_at=datetime.now(WIB).isoformat()))))
            index_cur.execute(
                "insert into index_summary_daily (code,close,date,captured_at) values ('COMPOSITE',%s,%s,now()) "
                "on conflict (code,date) do update set close=excluded.close,captured_at=now()",
                (comp.current, day))
        with db.connect() as conn, conn.cursor() as verify:
            verify.execute('select count(distinct code) from research.prices_pit where trade_date=%s', (day,))
            if verify.fetchone()[0] < len(rows) * .9:
                raise RuntimeError('Research prices remain incomplete; snapshot withheld')
            verify.execute('select max(trade_date) from research.prices_pit')
            if verify.fetchone()[0] != day:
                raise RuntimeError('Latest research session differs; snapshot withheld')
        from urllib.request import Request, urlopen
        import os
        with urlopen(Request(os.environ.get('IDX_API_BASE', 'http://api:8000').rstrip('/') +
                             '/api/cache/clear', method='POST'), timeout=30) as response:
            response.read()
        snapshot_cone_p10.main()
        if not (snapshot_cone_p10.OUTPUT / f'{day}.csv').exists():
            raise RuntimeError('P10 snapshot missing')
        print(json.dumps(dict(result, completed_at=datetime.now(WIB).isoformat())))


if __name__ == '__main__':
    receive(json.load(sys.stdin), '--dry-run' in sys.argv)
