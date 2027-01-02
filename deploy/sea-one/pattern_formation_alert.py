import argparse
import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from security_notify import send

WIB = ZoneInfo("Asia/Jakarta")
GROUPS = (
    "doubles",
    "triples",
    "rectangles",
    "triangles",
    "shoulders",
    "flags",
    "wedges",
    "pennants",
    "cups",
    "roundings",
    "channels",
    "broadenings",
    "formations",
)
LABELS = {"detected": "Kandidat baru", "confirmed": "Breakout baru"}
LIMIT = 5


def collect(universe, day, codes):
    matches = {}
    for stock in universe:
        code = stock["code"]
        if codes and code not in codes:
            continue
        scores = stock.get("confluence_scores") or {}
        for group in GROUPS:
            for pattern in stock.get(group) or ():
                state = pattern["state"]
                if state in {"confirmed", "retest"} and pattern.get("confirmed") == day:
                    event = "confirmed"
                elif (
                    state in {"detected", "confirmed", "retest"} and pattern.get("detected") == day
                ):
                    event = "detected"
                else:
                    continue
                key = (code, pattern["kind"])
                if matches.get(key, ("", None))[0] != "confirmed":
                    matches[key] = (event, scores.get(pattern["kind"]))
    return matches


def summary(matches, day, test=False):
    title = (
        "Market Labs | Uji Pattern Formation Alert"
        if test
        else "Market Labs | Pattern Formation Alert"
    )
    lines = [title, f"EOD {day}"]
    for event, label in LABELS.items():
        rows = [
            (code, kind, score)
            for (code, kind), (status, score) in matches.items()
            if status == event
        ]
        rows.sort(key=lambda r: (-(r[2] if r[2] is not None else -1), r[0], r[1]))
        lines.extend(("", f"{label} ({len(rows)})"))
        for code, kind, score in rows[:LIMIT]:
            suffix = "" if score is None else f" | Confluence {score}/100"
            lines.append(f"- {code} {kind}{suffix}")
        if len(rows) > LIMIT:
            lines.append(f"+{len(rows) - LIMIT} pola lainnya")
    return "\n".join(lines)


def fetch(base, path):
    with urlopen(f"{base}/api/{path}", timeout=25) as response:
        return json.load(response)


def run(base, day, state, codes, *, dry_run=False, test=False, get=fetch, deliver=send):
    if state.exists() and state.read_text().strip() >= day and not (dry_run or test):
        logging.info("Pattern Formation Alert already processed %s", day)
        return
    fresh = get(base, "freshness")
    if (
        fresh.get("withhold") is not False
        or fresh.get("expected") != day
        or fresh.get("panel_latest") != day
        or fresh.get("index_latest") != day
    ):
        logging.info("Pattern Formation Alert waiting for complete EOD %s", day)
        return
    screen = get(base, "screener/value")
    if screen.get("price_date") != day or not screen.get("universe"):
        raise RuntimeError("Freshness and Screener sessions differ")
    matches = collect(screen["universe"], day, codes)
    if dry_run:
        logging.info("%s", summary(matches, day, test=True))
        return
    if matches or test:
        deliver(summary(matches, day, test=test))
    if not test:
        pending = state.with_suffix(".tmp")
        pending.write_text(day + "\n")
        pending.replace(state)
    logging.info("Pattern Formation Alert processed %s with %d matches", day, len(matches))


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--test", action="store_true")
    args = parser.parse_args()
    if args.date and not (args.dry_run or args.test):
        parser.error("--date is for dry runs or tests")
    codes = {
        code.strip().upper()
        for code in os.getenv("IDX_PATTERN_ALERT_CODES", "").split(",")
        if code.strip()
    }
    run(
        os.environ["IDX_PATTERN_ALERT_BASE"].rstrip("/"),
        (args.date or datetime.now(WIB).date()).isoformat(),
        args.state,
        codes,
        dry_run=args.dry_run,
        test=args.test,
    )


if __name__ == "__main__":
    main()
