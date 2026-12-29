"""Build an IDX publication-evidence manifest from bulk IDX announcement & listing caches.

Matches each staged filing in offline-staged-unverified.json to:
  1. Its official instance.zip source_url and file_modified from idx-listing-2025.json.
  2. Its official IDX announcement (TglPengumuman + FinancialStatement PDF URL) from
     idx-announcements-2025-2026.json.

Only emits evidence for unambiguous matches; writes unmatched/ambiguous rows to a
separate diagnostic report.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from idx_scraper.idx_xbrl import check_source_url

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "financial-filings-idx"
STAGING_IN = DATA_DIR / "offline-staged-unverified.json"
STAGING_OUT = DATA_DIR / "offline-staged-with-urls.json"
ANNS_IN = DATA_DIR / "idx-announcements-2025-2026.json"
LISTING_IN = DATA_DIR / "idx-listing-2025.json"
EVIDENCE_OUT = DATA_DIR / "idx-publication-evidence-bulk.json"
REPORT_OUT = DATA_DIR / "idx-evidence-match-report.json"

FS_RE = re.compile(
    r"^FinancialStatement-(\d{4})-(I|II|III|Tahunan)-([A-Z0-9]{4})\.(pdf|xlsx)$",
    re.IGNORECASE,
)
PERIOD_MAP = {
    "i": "q1",
    "ii": "h1",
    "iii": "9m",
    "tahunan": "annual",
}
CORRECTION_RE = re.compile(r"\b(KOREKSI|REVISI|PERBAIKAN|RESTATE|RESTATEMENT)\b", re.IGNORECASE)


def normalize_url(raw: str) -> str:
    parts = urlsplit(raw.strip())
    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    url = urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
    check_source_url(url)
    return url


def parse_naive_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def main() -> None:
    staged = json.loads(STAGING_IN.read_text(encoding="utf-8-sig"))
    anns = json.loads(ANNS_IN.read_text(encoding="utf-8"))
    listing = json.loads(LISTING_IN.read_text(encoding="utf-8"))
    cache_dir = DATA_DIR / "instance"

    # Index announcements by (code, year, period_kind)
    ann_index: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for ann in anns:
        code = ann.get("code", "")
        if not code:
            continue
        best_pdf = None
        matched_keys: set[tuple[str, str, str]] = set()
        for att in ann.get("attachments") or []:
            m = FS_RE.match(att.get("name", ""))
            if not m:
                continue
            yr, per_raw, att_code, ext = m.groups()
            if att_code.upper() != code:
                continue
            kind = PERIOD_MAP[per_raw.lower()]
            key = (code, yr, kind)
            matched_keys.add(key)
            if ext.lower() == "pdf" and att.get("url"):
                best_pdf = att["url"]
        if not best_pdf:
            continue
        try:
            evidence_url = normalize_url(best_pdf)
        except ValueError:
            continue
        dt = parse_naive_iso(ann.get("published_at_raw"))
        if dt is None:
            continue
        is_correction = bool(CORRECTION_RE.search(ann.get("title", "")))
        for key in matched_keys:
            ann_index[key].append(
                {
                    "id2": ann.get("id2"),
                    "title": ann.get("title"),
                    "published_at_raw": ann.get("published_at_raw"),
                    "dt": dt,
                    "evidence_url": evidence_url,
                    "is_correction": is_correction,
                }
            )

    updated_staged: list[dict] = []
    evidence: list[dict] = []
    diagnostics: list[dict] = []
    stats: Counter[str] = Counter()

    for row in staged:
        row_copy = dict(row)
        cached_file = row["cached_file"]
        list_ref = listing.get(cached_file)

        if list_ref and not row_copy.get("source_url"):
            row_copy["source_url"] = list_ref["url"]
        if list_ref and not row_copy.get("file_modified"):
            row_copy["file_modified"] = list_ref.get("file_modified")

        updated_staged.append(row_copy)

        source_url = row_copy.get("source_url")
        if not source_url:
            stats["missing_source_url"] += 1
            diagnostics.append({"cached_file": cached_file, "status": "missing_source_url"})
            continue

        year = row["period_end"][:4]
        key = (row["code"], year, row["period_kind"])
        candidates = ann_index.get(key, [])
        if not candidates:
            stats["no_announcement"] += 1
            diagnostics.append({"cached_file": cached_file, "status": "no_announcement"})
            continue

        fm_dt = parse_naive_iso(row_copy.get("file_modified"))
        chosen = None
        match_mode = None

        # 1. Exact timestamp proximity between GetFinancialReport.File_Modified and TglPengumuman
        if fm_dt is not None:
            close = [c for c in candidates if abs((c["dt"] - fm_dt).total_seconds()) <= 3600]
            if len(close) == 1:
                chosen = close[0]
                match_mode = "exact_timestamp"
            elif len(close) > 1:
                close.sort(key=lambda c: abs((c["dt"] - fm_dt).total_seconds()))
                if abs((close[0]["dt"] - fm_dt).total_seconds()) <= 60:
                    chosen = close[0]
                    match_mode = "exact_timestamp_closest"

        # 2. Unique non-correction announcement
        if chosen is None:
            non_corr = [c for c in candidates if not c["is_correction"]]
            if len(non_corr) == 1 and len(candidates) == 1:
                chosen = non_corr[0]
                match_mode = "unique_announcement"
            elif len(non_corr) >= 1 and len(candidates) > 1:
                # Multiple announcements (e.g. original + correction); only pick if file_modified
                # wasn't close to anything — safer to report as ambiguous
                stats["ambiguous_multiple"] += 1
                diagnostics.append(
                    {
                        "cached_file": cached_file,
                        "status": "ambiguous_multiple",
                        "file_modified": row_copy.get("file_modified"),
                        "candidates": [
                            {
                                "published_at_raw": c["published_at_raw"],
                                "is_correction": c["is_correction"],
                                "title": c["title"],
                            }
                            for c in candidates
                        ],
                    }
                )
                continue
            else:
                stats["only_correction"] += 1
                diagnostics.append(
                    {
                        "cached_file": cached_file,
                        "status": "only_correction",
                        "file_modified": row_copy.get("file_modified"),
                    }
                )
                continue

        # Sanity check: publication date >= period_end
        if chosen["dt"].date().isoformat() < row["period_end"]:
            stats["before_period_end"] += 1
            diagnostics.append(
                {
                    "cached_file": cached_file,
                    "status": "before_period_end",
                    "published_at_raw": chosen["published_at_raw"],
                    "period_end": row["period_end"],
                }
            )
            continue

        zip_path = cache_dir / cached_file
        if not zip_path.exists():
            stats["missing_zip"] += 1
            diagnostics.append({"cached_file": cached_file, "status": "missing_zip"})
            continue

        sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        published_at = chosen["dt"].isoformat(timespec="seconds") + "+07:00"
        evidence.append(
            {
                "cached_file": cached_file,
                "sha256": sha256,
                "source_url": normalize_url(source_url),
                "publication_evidence": chosen["evidence_url"],
                "published_at": published_at,
            }
        )
        stats[f"matched_{match_mode}"] += 1

    STAGING_OUT.write_text(
        json.dumps(updated_staged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    EVIDENCE_OUT.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    REPORT_OUT.write_text(
        json.dumps(
            {
                "summary": dict(stats),
                "total_staged": len(staged),
                "total_matched": len(evidence),
                "unmatched": diagnostics,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"total_staged": len(staged), "total_matched": len(evidence), **stats}))


if __name__ == "__main__":
    main()
