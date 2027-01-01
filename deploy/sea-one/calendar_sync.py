"""Weekly Sea One task. Requires curl, python3-pil and tesseract-ocr-eng."""

import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import date
from io import BytesIO
from itertools import pairwise

from PIL import Image, ImageOps


def fetch(path):
    return subprocess.check_output(
        [
            "curl",
            "-fsS",
            "--max-time",
            "35",
            "--retry",
            "2",
            "--max-filesize",
            "8000000",
            "https://www.idx.id" + path,
        ]
    )


def read(image, mode=7, chars="0123456789"):
    buf = BytesIO()
    image.save(buf, "PNG")
    return (
        subprocess.check_output(
            [
                "tesseract",
                "stdin",
                "stdout",
                "--psm",
                str(mode),
                "-c",
                "tessedit_char_whitelist=" + chars,
            ],
            input=buf.getvalue(),
            timeout=15,
        )
        .decode()
        .strip()
    )


def rules(im, start, end):
    x, y = int(im.width * start), int(im.width * end)
    groups = []
    for i in range(im.height):
        if sum(im.crop((x, i, y, i + 1)).histogram()[:185]) > (y - x) * 0.88:
            if not groups or i > groups[-1][1] + 2:
                groups.append([i, i])
            groups[-1][1] = i
    return groups


def cell(im, a, b, top, bottom):
    img = im.crop((a, top + 4, b, bottom - 4))
    img = img.crop(
        (0, max(0, img.height // 2 - 19), img.width, min(img.height, img.height // 2 + 19))
    )
    box = ImageOps.invert(img).point(lambda p: 255 if p > 110 else 0).getbbox()
    if not box:
        return None
    img = ImageOps.expand(img.crop(box), 5, 255)
    return img.resize((img.width * 3, img.height * 3))


def number(img):
    return int(read(ImageOps.expand(img.crop(ImageOps.invert(img).getbbox()), 24, 255)))


def extract(year, path):
    im = Image.open(BytesIO(fetch(path)))
    if im.width * im.height > 20000000:
        raise ValueError("unexpected resolution")
    im = im.convert("L").resize((1275, 2100))
    text = read(im, 6, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ")
    total = re.search(r"JUMLAH HARI BURSA +(\d{3})", text)
    if not total or f"TAHUN {year}" not in text:
        raise ValueError("calendar title or total missing")
    lines = rules(im, 0.42, 0.8)
    head = next(i for i, j in lines if j - i > 20)
    start = next(j for i, j in lines if i == head)
    end = next(i for i, j in lines if i > start and j - i > 10)

    def intervals(grid):
        marks = [[start, start]] + [[i, j] for i, j in grid if start < i < end] + [[end, end]]
        return [(left[1], right[0]) for left, right in pairwise(marks)]

    months = intervals(rules(im, 0.1, 0.21))
    if len(months) != 12:
        raise ValueError("unrecognized month grid")
    counts = [number(cell(im, 1069, 1165, t, b)) for t, b in months]
    rows = intervals(lines)
    labels = Image.new("L", (650, len(rows) * 140), 255)
    days = []
    for i, (t, b) in enumerate(rows):
        label = cell(im, 290, 388, t, b)
        value = cell(im, 400, 480, t, b)
        if label is None:
            continue
        if value is None:
            raise ValueError("partial row")
        labels.paste(label, ((650 - label.width) // 2, i * 140 + (140 - label.height) // 2))
        month = next(n for n, (a, z) in enumerate(months, 1) if a <= (t + b) // 2 <= z)
        days.append(date(year, month, number(value)))
    names = read(labels, 6, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz").splitlines()
    if names != [["Senin", "Selasa", "Rabu", "Kamis", "Jumat"][d.weekday()] for d in days]:
        raise ValueError("weekday mismatch")
    return dict(
        year=year,
        dates=[d.isoformat() for d in days],
        sessions=counts,
        total=int(total[1]),
        source="https://www.idx.id" + path,
    )


def notify(message):
    body = urllib.parse.urlencode(
        dict(chat_id=os.environ["TELEGRAM_CHAT_ID"], text=message)
    ).encode()
    url = "https://api.telegram.org/bot" + os.environ["TELEGRAM_BOT_TOKEN"] + "/sendMessage"
    with urllib.request.urlopen(url, body, timeout=15) as response:
        if not json.load(response)["ok"]:
            raise RuntimeError("notification failed")


def main():
    today = date.today()
    index = json.loads(fetch("/primary/AboutUs/GetTradingHolidays?lang=id"))["data"]
    for year in (today.year, today.year + 1):
        entries = [r for r in index if r["title"].strip() == str(year)]
        if not entries and year > today.year and today.month < 12:
            continue
        if len(entries) != 1:
            raise ValueError(f"calendar missing or ambiguous for {year}")
        path = urllib.parse.urlsplit(entries[0]["imageUrl"]).path
        if not re.fullmatch(r"/media/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+\.(jpg|png)", path):
            raise ValueError("unexpected media path")
        record = extract(year, path)
        if "--dry-run" in sys.argv:
            sys.stdout.write(json.dumps(record) + chr(10))
            continue
        status = (
            subprocess.check_output(
                [
                    "sudo",
                    "-n",
                    "docker",
                    "compose",
                    "exec",
                    "-T",
                    "eod",
                    "python",
                    "-m",
                    "idx_scraper.exchange_calendar",
                ],
                input=json.dumps(record).encode(),
                timeout=45,
            )
            .decode()
            .strip()
        )
        sys.stdout.write(f"{year} {status} {record['total']} sessions\n")
        if status == "changed":
            notify(
                f"Market Labs: kalender BEI {year} diperbarui. {len(record['dates'])} hari libur, {record['total']} sesi. {record['source']}"
            )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.stderr.write(f"Calendar sync failed: {type(exc).__name__}\n")
        if "--dry-run" in sys.argv:
            raise
        notify(
            f"Market Labs: periksa sinkronisasi kalender BEI ({type(exc).__name__}). Kalender terakhir tetap tersimpan."
        )
        sys.exit(1)
