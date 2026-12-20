"""Muat snapshot Financial Data and Ratio dari Statistik Digital IDX."""

from __future__ import annotations

import argparse
from calendar import monthrange
from datetime import date, datetime, timedelta

from dotenv import load_dotenv

from idx_scraper.fundamentals import refresh_snapshot
from idx_scraper.timeutil import WIB


def _month_end(value: str) -> date:
    try:
        month = date.fromisoformat(f"{value}-01")
    except ValueError:
        raise argparse.ArgumentTypeError("Gunakan YYYY-MM") from None
    return month.replace(day=monthrange(month.year, month.month)[1])


def main() -> int:
    today = datetime.now(WIB).date()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--month",
        type=_month_end,
        default=today.replace(day=1) - timedelta(days=1),
        metavar="YYYY-MM",
    )
    args = parser.parse_args()
    if args.month >= today:
        parser.error("Pilih bulan yang sudah berakhir")
    load_dotenv()
    try:
        count = refresh_snapshot(args.month)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Fundamental IDX {args.month:%Y-%m}: {count} emiten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
