import argparse
import json
import logging
import os
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

WINDOW = 300
COOLDOWN = 1800
LOG_LIMIT = 20_000
RULES = {
    "rate_limited": (20, "Permintaan dibatasi"),
    "access_denied": (30, "Akses ditolak"),
    "turnstile_failed": (15, "Verifikasi Turnstile gagal"),
    "server_error": (10, "Respons server 5xx"),
}


def count_events(lines, now):
    requests = defaultdict(set)
    for line in lines:
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                continue
            request_id = row["request_id"]
            stamp = datetime.fromisoformat(row["time"]).timestamp()
            status = row["status"]
            event = row["event"]
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        if not isinstance(request_id, str) or not request_id or not now - WINDOW <= stamp <= now:
            continue
        if isinstance(event, str) and event in RULES:
            requests[event].add(request_id)
        if isinstance(status, int) and 500 <= status < 600:
            requests["server_error"].add(request_id)
    return {event: len(ids) for event, ids in requests.items()}


def send(message):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    body = urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": message}).encode()
    try:
        with urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=12) as res:
            if not json.load(res)["ok"]:
                raise RuntimeError("Telegram rejected the notification")
    except (OSError, ValueError, KeyError):
        raise RuntimeError("Telegram delivery failed") from None


def notify(lines, state_path, now, deliver=send):
    try:
        last = json.loads(state_path.read_text())
    except FileNotFoundError:
        last = {}
    counts = count_events(lines, now)
    due = [
        (event, label, counts[event])
        for event, (minimum, label) in RULES.items()
        if counts.get(event, 0) >= minimum and now - last.get(event, 0) >= COOLDOWN
    ]
    if not due:
        return False
    stamp = datetime.fromtimestamp(now, timezone(timedelta(hours=7))).strftime("%d-%m-%Y %H:%M WIB")
    items = "\n".join(f"- {label}: {count}" for _, label, count in due)
    deliver(f"Market Labs | Keamanan Sea One\n{stamp} | 5 menit terakhir\n{items}")
    last.update({event: now for event, _, _ in due})
    temp = state_path.with_suffix(".tmp")
    temp.write_text(json.dumps(last))
    temp.replace(state_path)
    logging.info("Security notification delivered: %s", ", ".join(event for event, _, _ in due))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.test:
        send("Market Labs | Uji notifikasi keamanan Sea One. Ini pesan tes.")
        logging.info("Test notification accepted by Telegram")
        return
    if args.state is None:
        parser.error("--state is required")
    now = time.time()
    logs = subprocess.run(
        [
            "/usr/bin/docker",
            "logs",
            "--since",
            f"{WINDOW}s",
            "--tail",
            str(LOG_LIMIT),
            "market-labs-login-proxy-1",
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=10,
    )
    notify(logs.stdout.splitlines(), args.state, now)


if __name__ == "__main__":
    main()
