"""Ambil lampiran XBRL resmi IDX sejak 2025, lalu normalisasi ke berkas impor.

Berkas hasil ditulis ke data/financial-filings-idx/. Unduhan disimpan sebagai cache,
sehingga perintah bisa dilanjutkan tanpa mengunduh ulang. Tanggal publikasi
perlu diverifikasi sebelum hasil dapat diimpor.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from curl_cffi import requests as cf_requests

from idx_scraper.idx_xbrl import check_source_url, extract_facts, metadata_from_instance

LISTING = "https://www.idx.co.id/primary/ListedCompany/GetFinancialReport"
REFERER = "https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan"
PERIODES = ("audit", "TW1", "TW2", "TW3")
YEARS = (2025, 2026)
OUT = Path(__file__).resolve().parents[1] / "data" / "financial-filings-idx"


def session() -> cf_requests.Session:
    s = cf_requests.Session()
    s.headers.update({"Referer": REFERER})
    return s


class SourceAccessDenied(RuntimeError):
    pass


def get(s: cf_requests.Session, url: str, *, json_body: bool) -> object:
    check_source_url(url)
    last = None
    for attempt in range(8):
        try:
            response = s.get(url, timeout=60, allow_redirects=False)
        except Exception as exc:
            last = exc
        else:
            if response.status_code == 200:
                return response.json() if json_body else response.content
            if response.status_code in (401, 403, 429):
                raise SourceAccessDenied(
                    f"IDX menghentikan akses dengan HTTP {response.status_code}"
                )
            last = f"HTTP {response.status_code}"
        time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"{url[:120]} gagal: {last}")


def list_attachments(s: cf_requests.Session, year: int, periode: str) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        url = (
            f"{LISTING}?indexFrom={page}&pageSize=100&year={year}&reportType=rdf"
            f"&Periode={periode}&SortColumn=KodeEmiten&SortOrder=asc"
        )
        data = get(s, url, json_body=True)
        results = data["Results"]
        rows.extend(results)
        if not results or len(rows) >= data["ResultCount"]:
            return rows
        page += 1
        time.sleep(3)


def instance_refs(s: cf_requests.Session) -> list[dict]:
    refs: dict[tuple[str, str], dict] = {}
    for year in YEARS:
        for periode in PERIODES:
            for row in list_attachments(s, year, periode):
                code = row["KodeEmiten"]
                if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9]{4}", code):
                    continue
                for attachment in row["Attachments"]:
                    if attachment["File_Name"].lower() != "instance.zip":
                        continue
                    refs.setdefault(
                        (code, f"{year}-{periode}"),
                        {
                            "code": code,
                            "periode": periode,
                            "year": year,
                            "file_modified": attachment["File_Modified"],
                            "url": "https://www.idx.co.id" + quote(attachment["File_Path"]),
                        },
                    )
    return list(refs.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="Batasi jumlah unduhan untuk uji")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cache = OUT / "instance"
    cache.mkdir(exist_ok=True)

    s = session()
    refs = instance_refs(s)
    if args.limit:
        refs = refs[: args.limit]
    print(f"Lampiran instance.zip: {len(refs)}", flush=True)

    filings: list[dict] = []
    failures: list[dict] = []
    for index, ref in enumerate(refs, 1):
        name = f"{ref['code']}-{ref['year']}-{ref['periode']}.zip"
        path = cache / name
        try:
            if not path.exists():
                path.write_bytes(get(s, ref["url"], json_body=False))
                time.sleep(0.4)
            data = path.read_bytes()
            meta = metadata_from_instance(
                data,
                ref["code"],
                ref["periode"],
                "",
                ref["url"],
            )
            facts = extract_facts(data, meta)
            del meta["published_at"], meta["entity_identifier"]
            filings.append(
                dict(
                    meta,
                    facts={k: str(v) for k, v in facts.items()},
                    file_modified=ref["file_modified"],
                    publication_status="unverified",
                )
            )
        except SourceAccessDenied:
            raise
        except Exception as exc:
            failures.append({**{k: ref[k] for k in ("code", "periode", "year")}, "error": str(exc)})
        if index % 100 == 0:
            print(f"{index}/{len(refs)} diproses, {len(filings)} valid", flush=True)

    filings.sort(key=lambda row: (row["code"], row["period_end"], row["period_kind"]))
    (OUT / "staged-unverified.json").write_text(
        json.dumps(filings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (OUT / "failures.json").write_text(
        json.dumps(failures, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Valid: {len(filings)}, gagal: {len(failures)}", flush=True)


if __name__ == "__main__":
    main()
