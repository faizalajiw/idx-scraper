from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict
from pydantic import BaseModel, ConfigDict, HttpUrl, StringConstraints, TypeAdapter

from idx_scraper import db
from idx_scraper.financial_filings import Filing, import_filings
from idx_scraper.idx_xbrl import (
    MAX_BYTES,
    PERIOD_KIND_BY_PERIODE,
    check_source_url,
    extract_facts,
    metadata_from_instance,
)

IDENTITY = ("code", "period_start", "period_end", "period_kind", "scope")
IDX_PERIODS = {kind: period for period, kind in PERIOD_KIND_BY_PERIODE.items()}


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cached_file: str
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    source_url: HttpUrl
    publication_evidence: HttpUrl
    published_on: str | None = None
    published_at: str | None = None


def reconcile(
    staging: Path, evidence_file: Path, existing: set[tuple[str, ...]]
) -> tuple[list[dict], list[dict]]:
    rows = json.loads(staging.read_text(encoding="utf-8-sig"))
    evidence = TypeAdapter(list[Evidence]).validate_json(evidence_file.read_bytes())
    by_file = {item.cached_file: item for item in evidence}
    if len(by_file) != len(evidence):
        raise ValueError("Manifest memuat bukti berulang untuk lampiran yang sama")
    staged_files = {row["cached_file"] for row in rows}
    if len(staged_files) != len(rows) or by_file.keys() - staged_files:
        raise ValueError("Nama lampiran staging ganda atau manifest merujuk lampiran di luar staging")

    accepted, results = [], []
    cache = staging.parent / "instance"
    for row in rows:
        name = row["cached_file"]
        item = by_file.get(name)
        result = {key: row[key] for key in IDENTITY}
        result["cached_file"] = name
        identity = tuple(result[key] for key in IDENTITY)
        if identity in existing:
            result["status"] = "already_in_db"
        elif item is None:
            result["status"] = "missing_publication_evidence"
        else:
            result["evidence"] = item.model_dump(mode="json", exclude_none=True)
            try:
                check_source_url(str(item.source_url))
                check_source_url(str(item.publication_evidence))
                if row.get("source_url") and str(HttpUrl(row["source_url"])) != str(item.source_url):
                    raise ValueError("URL lampiran berbeda dari staging")
                path = cache / name
                if path.name != name or path.resolve().parent != cache.resolve():
                    raise ValueError("Nama lampiran cache tidak valid")
                with path.open("rb") as attachment:
                    data = attachment.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != item.sha256:
                    raise ValueError("Ukuran atau SHA-256 lampiran tidak cocok")
                metadata = metadata_from_instance(
                    data, row["code"], IDX_PERIODS[row["period_kind"]],
                    item.published_at or "", str(item.source_url),
                )
                if any(metadata[key] != row[key] for key in (*IDENTITY, "currency", "audit_status")):
                    raise ValueError("Identitas laporan XBRL berbeda dari staging")
                facts = extract_facts(data, metadata)
                metadata.pop("entity_identifier")
                metadata.update(published_on=item.published_on, published_at=item.published_at)
                filing = Filing.model_validate(dict(metadata, facts=facts))
                staged_filing = Filing.model_validate(dict(metadata, facts=row["facts"]))
                if filing.facts != staged_filing.facts:
                    raise ValueError("Angka XBRL berbeda dari hasil normalisasi staging")
            except (OSError, ValueError) as exc:
                result.update(status="rejected", reason=str(exc))
            else:
                accepted.append(filing.model_dump(mode="json", exclude_none=True))
                result["status"] = "ready"
        results.append(result)
    return accepted, results


def main() -> None:
    parser = argparse.ArgumentParser(description="Cocokkan staging XBRL dengan bukti publikasi IDX")
    parser.add_argument("staging", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--import-db", action="store_true")
    args = parser.parse_args()
    if len({path.resolve() for path in (args.staging, args.evidence, args.output, args.report)}) != 4:
        parser.error("Gunakan berkas terpisah untuk staging, manifest, hasil, dan ringkasan")
    load_dotenv()
    endpoint = conninfo_to_dict(db.dsn())
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if endpoint.get("host") not in local_hosts or endpoint.get("hostaddr", "127.0.0.1") not in local_hosts:
        parser.error("Jalur ini hanya menerima database lokal")
    with db.connect() as conn:
        existing = set(conn.execute("""
            select code, period_start::text, period_end::text, period_kind, scope
            from research.financial_filings
        """).fetchall())
    accepted, results = reconcile(args.staging, args.evidence, existing)
    summary = dict(Counter(row["status"] for row in results))
    payload = (json.dumps(accepted, ensure_ascii=False, indent=2) + "\n").encode()
    args.output.write_bytes(payload)
    args.report.write_text(json.dumps({"summary": summary, "rows": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.import_db and accepted:
        summary["inserted"], summary["duplicates"] = import_filings(payload)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
