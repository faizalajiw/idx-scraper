from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from idx_scraper import db
from idx_scraper.financial_filings import history, import_filings

DDL = Path(__file__).resolve().parents[1] / "sql" / "financial_filings.sql"


def main() -> None:
    parser = argparse.ArgumentParser(description="Riwayat laporan keuangan emiten")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    upload = commands.add_parser("import")
    upload.add_argument("file", type=Path)
    read = commands.add_parser("history")
    read.add_argument("code")
    read.add_argument("--as-of", type=datetime.fromisoformat)
    read.add_argument("--recorded-as-of", type=datetime.fromisoformat)
    args = parser.parse_args()
    load_dotenv()

    if args.command == "init":
        with db.connect(autocommit=False) as conn:
            conn.execute("select pg_advisory_xact_lock(hashtext('research.financial_filings'))")
            conn.execute(DDL.read_text(encoding="utf-8"))
        print("Skema histori laporan keuangan siap.")
    elif args.command == "import":
        try:
            inserted, duplicates = import_filings(args.file.read_bytes())
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps({"inserted": inserted, "duplicates": duplicates}))
    else:
        rows = history(args.code, args.as_of or datetime.now(UTC), args.recorded_as_of)
        print(json.dumps(rows, default=str, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
