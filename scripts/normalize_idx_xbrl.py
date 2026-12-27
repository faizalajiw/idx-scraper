from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.error import URLError
from xml.etree.ElementTree import ParseError

from dotenv import load_dotenv

from idx_scraper.financial_filings import import_filings
from idx_scraper.idx_xbrl import MAX_BYTES, download, normalize


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalisasi lampiran XBRL resmi IDX")
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--input", type=Path, help="Lampiran resmi yang sudah diunduh")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--import-db", action="store_true")
    args = parser.parse_args()
    try:
        metadata = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
        if not isinstance(metadata, dict):
            raise ValueError("Metadata harus berupa objek JSON")
        if args.input:
            with args.input.open("rb") as file:
                data = file.read(MAX_BYTES + 1)
        else:
            data = download(metadata["source_url"])
        filing = normalize(data, metadata)
        payload = json.dumps([filing.model_dump(mode="json")], indent=2).encode() + b"\n"
        with args.output.open("xb") as file:
            file.write(payload)
        if args.import_db:
            load_dotenv()
            inserted, duplicates = import_filings(payload)
            print(json.dumps({"inserted": inserted, "duplicates": duplicates}))
    except (ValueError, TypeError, KeyError, ParseError, OSError, URLError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
