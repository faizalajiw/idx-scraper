import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import date, datetime, time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from idx_scraper.client import IDXClient
from idx_scraper.cf_transport import HttpTransport
from idx_scraper.timeutil import WIB
from idx_scraper.health import expected_trading_date


def run(args):
    now = datetime.now(WIB)
    if now.date() < date.fromisoformat(args.not_before):
        print('Skipped before activation date', flush=True)
        return
    if expected_trading_date(now) != now.date() or not time(17, 45) <= now.time() < time(23):
        print('Skipped outside exchange closing window', flush=True)
        return
    receipt = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'MarketLabs' / 'closing' / f'{now.date()}.json'
    if args.scheduled and receipt.exists():
        print('Already completed for this session', flush=True)
        return
    client = IDXClient()
    client.session = HttpTransport()
    client._warmed = True
    try:
        stocks = client.fetch_stock_summary(now.strftime('%Y%m%d'))
        indices = client.fetch_index_list()
    finally:
        client.close()
    bundle = dict(session=now.date().isoformat(), captured_at=now.isoformat(),
                  stocks=[r.model_dump(mode='json') for r in stocks],
                  indices=[q.model_dump(mode='json') for q in indices])
    if not stocks or not indices:
        raise RuntimeError('IDX returned no stocks or indices')
    receiver = Path(__file__).with_name('local_receive.py').read_text(encoding='utf-8')
    envelope = json.dumps(dict(code=receiver, bundle=bundle, dry_run=not args.scheduled))
    loader = "import json,sys; e=json.load(sys.stdin); scope={'__name__':'local_receiver'}; exec(compile(e['code'],'local_receive.py','exec'),scope); scope['receive'](e['bundle'],e['dry_run'])"
    encoded = base64.b64encode(loader.encode()).decode()
    remote = 'cd /home/ubuntu/market-labs && sudo -n docker compose exec -T eod python -c "import base64;exec(base64.b64decode(\'' + encoded + '\'))"'
    command = ['ssh', '-T', '-i', str(Path.home() / '.ssh' / 'id_ed25519_sumopod'),
               '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3',
               'ubuntu@100.117.130.117', remote]
    print(json.dumps(dict(started_at=now.isoformat(), stocks=len(stocks), dry_run=not args.scheduled)), flush=True)
    result = subprocess.run(command, input=envelope, text=True, encoding='utf-8', timeout=1800,
                            capture_output=True)
    print(result.stdout, flush=True)
    if result.returncode:
        raise RuntimeError(f'Remote transfer failed ({result.returncode}): {result.stderr[-3000:]}')
    if args.scheduled:
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(dict(session=now.date().isoformat(), completed_at=datetime.now(WIB).isoformat(),
                                           result=result.stdout)), encoding='utf-8')
    print('Completed', datetime.now(WIB).isoformat(), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--scheduled', action='store_true')
    parser.add_argument('--not-before', default='2026-12-24')
    arguments = parser.parse_args()
    run(arguments)
