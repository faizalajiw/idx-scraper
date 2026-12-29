"""Download, normalize, and match 2026 IDX XBRL filings against cached IDX announcements.

Uses curl_cffi(impersonate="chrome") with resumable disk caching under
data/financial-filings-idx/instance/. Outputs:
  - data/financial-filings-idx/staged-2026.json
  - data/financial-filings-idx/failures-2026.json
  - data/financial-filings-idx/idx-publication-evidence-2026.json
  - data/financial-filings-idx/idx-evidence-match-report-2026.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from curl_cffi import requests as cf_requests

from idx_scraper.idx_xbrl import MAX_BYTES, check_source_url, extract_facts, metadata_from_instance

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "financial-filings-idx"
CACHE_DIR = DATA_DIR / "instance"
LISTING_IN = DATA_DIR / "idx-listing-2026.json"
ANNS_IN = DATA_DIR / "idx-announcements-2025-2026.json"
REFERER = "https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan"

FS_RE = re.compile(
    r"^FinancialStatement-(\d{4})-(I|II|III|Tahunan)-([A-Z0-9]{4})\.(pdf|xlsx)$",
    re.IGNORECASE,
)
PERIOD_MAP = {"i": "q1", "ii": "h1", "iii": "9m", "tahunan": "annual"}
CORRECTION_RE = re.compile(r"\b(KOREKSI|REVISI|PERBAIKAN|RESTATE|RESTATEMENT)\b", re.IGNORECASE)

_thread_local = threading.local()
_rate_lock = threading.Lock()
_backoff_until = 0.0


def get_session() -> cf_requests.Session:
    if not hasattr(_thread_local, "session"):
        s = cf_requests.Session(impersonate="chrome")
        s.headers.update({"Referer": REFERER})
        _thread_local.session = s
    return _thread_local.session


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


def download_one(name: str, ref: dict) -> tuple[str, str, str | None]:
    """Return (name, status, error)."""
    global _backoff_until
    path = CACHE_DIR / name
    if path.exists() and path.stat().st_size > 0:
        return name, "cached", None

    url = ref["url"]
    check_source_url(url)
    last_err: str | None = None
    for attempt in range(5):
        with _rate_lock:
            wait = _backoff_until - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = get_session().get(url, timeout=45, allow_redirects=False)
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            data = r.content
            if len(data) > MAX_BYTES:
                return name, "failed", f"exceeds MAX_BYTES ({len(data)})"
            tmp = path.with_suffix(".zip.part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return name, "downloaded", None
        if r.status_code in (403, 429):
            pause = 10 * (attempt + 1)
            with _rate_lock:
                _backoff_until = max(_backoff_until, time.monotonic() + pause)
            last_err = f"HTTP {r.status_code}"
            continue
        if r.status_code == 404:
            return name, "failed", "HTTP 404"
        last_err = f"HTTP {r.status_code}"
        time.sleep(3 * (attempt + 1))
    return name, "failed", last_err


def build_ann_index(anns: list[dict]) -> dict[tuple[str, str, str], list[dict]]:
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
            matched_keys.add((code, yr, kind))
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
    return ann_index


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    listing = json.loads(LISTING_IN.read_text(encoding="utf-8"))
    items = sorted(listing.items())
    if args.limit:
        items = items[: args.limit]

    dl_stats: Counter[str] = Counter()
    dl_failures: list[dict] = []
    if not args.skip_download:
        print(f"Downloading {len(items)} 2026 archives with {args.workers} workers...", flush=True)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(download_one, name, ref) for name, ref in items]
            for i, fut in enumerate(as_completed(futs), 1):
                name, status, err = fut.result()
                dl_stats[status] += 1
                if err:
                    dl_failures.append({"cached_file": name, "stage": "download", "error": err})
                if i % 200 == 0 or i == len(items):
                    print(
                        f"  dl {i}/{len(items)}: cached={dl_stats['cached']} "
                        f"downloaded={dl_stats['downloaded']} failed={dl_stats['failed']}",
                        flush=True,
                    )

    print("Normalizing downloaded 2026 archives...", flush=True)
    staged: list[dict] = []
    parse_failures: list[dict] = list(dl_failures)
    for i, (name, ref) in enumerate(items, 1):
        path = CACHE_DIR / name
        if not path.exists() or path.stat().st_size == 0:
            continue
        try:
            data = path.read_bytes()
            meta = metadata_from_instance(data, ref["code"], ref["periode"], "", ref["url"])
            facts = extract_facts(data, meta)
            del meta["published_at"], meta["entity_identifier"]
            staged.append(
                dict(
                    meta,
                    cached_file=name,
                    facts={k: str(v) for k, v in facts.items()},
                    file_modified=ref.get("file_modified"),
                    publication_status="unverified",
                )
            )
        except Exception as exc:
            parse_failures.append({"cached_file": name, "stage": "parse", "error": str(exc)})
        if i % 300 == 0 or i == len(items):
            print(
                f"  parse {i}/{len(items)}: staged={len(staged)} failures={len(parse_failures)}",
                flush=True,
            )

    staged.sort(key=lambda r: (r["code"], r["period_end"], r["period_kind"]))
    (DATA_DIR / "staged-2026.json").write_text(
        json.dumps(staged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (DATA_DIR / "failures-2026.json").write_text(
        json.dumps(parse_failures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("Matching against cached IDX announcements...", flush=True)
    anns = json.loads(ANNS_IN.read_text(encoding="utf-8"))
    ann_index = build_ann_index(anns)

    evidence: list[dict] = []
    diagnostics: list[dict] = []
    stats: Counter[str] = Counter()

    for row in staged:
        cached_file = row["cached_file"]
        source_url = row.get("source_url")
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

        fm_dt = parse_naive_iso(row.get("file_modified"))
        chosen = None
        match_mode = None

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

        if chosen is None:
            non_corr = [c for c in candidates if not c["is_correction"]]
            if len(non_corr) == 1 and len(candidates) == 1:
                chosen = non_corr[0]
                match_mode = "unique_announcement"
            elif len(non_corr) >= 1 and len(candidates) > 1:
                stats["ambiguous_multiple"] += 1
                diagnostics.append(
                    {
                        "cached_file": cached_file,
                        "status": "ambiguous_multiple",
                        "file_modified": row.get("file_modified"),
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
                        "file_modified": row.get("file_modified"),
                    }
                )
                continue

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

        sha256 = hashlib.sha256((CACHE_DIR / cached_file).read_bytes()).hexdigest()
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

    (DATA_DIR / "idx-publication-evidence-2026.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (DATA_DIR / "idx-evidence-match-report-2026.json").write_text(
        json.dumps(
            {
                "summary": dict(stats),
                "download": dict(dl_stats),
                "total_staged": len(staged),
                "total_failures": len(parse_failures),
                "total_matched": len(evidence),
                "unmatched": diagnostics,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "total_staged": len(staged),
                "total_failures": len(parse_failures),
                "total_matched": len(evidence),
                **stats,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
