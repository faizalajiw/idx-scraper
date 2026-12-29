"""Fetch IDX financial statement announcements and report listing metadata in bulk.

Uses curl_cffi with Chrome impersonation to read official idx.co.id endpoints
and caches raw JSON responses under data/financial-filings-idx/.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from curl_cffi import requests as cf_requests

from idx_scraper.idx_xbrl import check_source_url

OUT = Path(__file__).resolve().parents[1] / "data" / "financial-filings-idx"
ANN_URL = "https://www.idx.co.id/primary/ListedCompany/GetAnnouncement"
LISTING_URL = "https://www.idx.co.id/primary/ListedCompany/GetFinancialReport"
ANN_REFERER = "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/"
LISTING_REFERER = "https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan"

PERIODES = ("audit", "TW1", "TW2", "TW3")
YEARS = (2025,)


def make_session() -> cf_requests.Session:
    return cf_requests.Session(impersonate="chrome")


def get_json(s: cf_requests.Session, url: str, referer: str) -> dict:
    check_source_url(url)
    last: object = None
    for attempt in range(6):
        try:
            r = s.get(url, headers={"Referer": referer}, timeout=40, allow_redirects=False)
        except Exception as exc:
            last = exc
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code in (401, 403, 429):
                wait = 15 * (attempt + 1)
                print(f"  HTTP {r.status_code}, backoff {wait}s...", flush=True)
                time.sleep(wait)
                last = f"HTTP {r.status_code}"
                continue
            last = f"HTTP {r.status_code}"
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"{url[:140]} gagal: {last}")


def fetch_announcements(s: cf_requests.Session) -> list[dict]:
    out_path = OUT / "idx-announcements-2025-2026.json"
    if out_path.exists():
        rows = json.loads(out_path.read_text(encoding="utf-8"))
        print(f"Announcements cache loaded: {len(rows)}", flush=True)
        return rows

    page_size = 200
    page = 0
    rows: list[dict] = []
    seen_ids: set[str] = set()
    total: int | None = None

    while True:
        url = (
            f"{ANN_URL}?kodeEmiten=&emitenType=s&indexFrom={page}&pageSize={page_size}"
            "&dateFrom=20250101&dateTo=20261228&lang=id"
            "&keyword=Penyampaian+Laporan+Keuangan"
        )
        data = get_json(s, url, ANN_REFERER)
        if total is None:
            total = int(data.get("ResultCount") or 0)
            print(f"Announcements ResultCount: {total}", flush=True)
        replies = data.get("Replies") or []
        if not replies:
            break
        for item in replies:
            p = item.get("pengumuman") or {}
            id2 = str(p.get("Id2") or "")
            if id2 and id2 in seen_ids:
                continue
            if id2:
                seen_ids.add(id2)
            rows.append(
                {
                    "code": str(p.get("Kode_Emiten") or "").strip().upper(),
                    "id2": id2,
                    "no": str(p.get("NoPengumuman") or "").strip(),
                    "title": str(p.get("JudulPengumuman") or "").strip(),
                    "published_at_raw": str(p.get("TglPengumuman") or "").strip(),
                    "attachments": [
                        {
                            "name": str(a.get("OriginalFilename") or "").strip(),
                            "url": str(a.get("FullSavePath") or "").strip(),
                        }
                        for a in (item.get("attachments") or [])
                    ],
                }
            )
        print(f"  ann page {page}: fetched {len(replies)}, total unique {len(rows)}/{total}", flush=True)
        if len(replies) < page_size or (total and len(rows) >= total):
            break
        page += 1
        time.sleep(0.8)

    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rows


def fetch_listing_refs(s: cf_requests.Session) -> dict[str, dict]:
    out_path = OUT / "idx-listing-2025.json"
    if out_path.exists():
        data = json.loads(out_path.read_text(encoding="utf-8"))
        print(f"Listing cache loaded: {len(data)}", flush=True)
        return data

    refs: dict[str, dict] = {}
    for year in YEARS:
        for periode in PERIODES:
            page = 1
            seen = 0
            total: int | None = None
            while True:
                url = (
                    f"{LISTING_URL}?indexFrom={page}&pageSize=100&year={year}&reportType=rdf"
                    f"&Periode={periode}&SortColumn=KodeEmiten&SortOrder=asc"
                )
                data = get_json(s, url, LISTING_REFERER)
                if total is None:
                    total = int(data.get("ResultCount") or 0)
                results = data.get("Results") or []
                seen += len(results)
                for row in results:
                    code = row.get("KodeEmiten")
                    if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9]{4}", code):
                        continue
                    for attachment in row.get("Attachments") or []:
                        if str(attachment.get("File_Name") or "").lower() != "instance.zip":
                            continue
                        key = f"{code}-{year}-{periode}.zip"
                        refs.setdefault(
                            key,
                            {
                                "code": code,
                                "year": year,
                                "periode": periode,
                                "file_modified": attachment.get("File_Modified"),
                                "url": "https://www.idx.co.id" + quote(attachment["File_Path"]),
                            },
                        )
                print(
                    f"  listing {year}-{periode} p{page}: {seen}/{total} (instances={len(refs)})",
                    flush=True,
                )
                if not results or seen >= total:
                    break
                page += 1
                time.sleep(1.0)

    out_path.write_text(json.dumps(refs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return refs


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    s = make_session()
    anns = fetch_announcements(s)
    refs = fetch_listing_refs(s)
    print(f"DONE: announcements={len(anns)}, listing_instances={len(refs)}", flush=True)


if __name__ == "__main__":
    main()
