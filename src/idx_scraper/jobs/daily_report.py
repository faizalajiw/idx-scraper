import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from idx_scraper.health import expected_trading_date


def _snapshot(path: Path, day: date) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if data["day"] != day.isoformat():
        raise ValueError(f"Snapshot date mismatch: {path.name}")
    return data


def _forecasts(path: Path, day: date) -> dict:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            return {
                row["ticker"]: row
                for row in csv.DictReader(handle)
                if row["session"] == day.isoformat() and row["horizon_sessions"] == "5"
            }
    except FileNotFoundError:
        return {}


def _candidates(snapshot: dict) -> dict:
    return {row["code"]: row for row in snapshot["rows"] if row["score"] >= 70}


def write_daily_report(now: datetime, snapshots: Path) -> Path | None:
    day = now.date()
    if expected_trading_date(now) != day:
        return None
    previous_day = expected_trading_date(now - timedelta(days=1))
    confluence_dir = snapshots / "confluence"
    confluence = _snapshot(confluence_dir / f"snapshot-{day}.json", day)
    previous = _snapshot(confluence_dir / f"snapshot-{previous_day}.json", previous_day)
    momentum = _snapshot(snapshots / "momentum" / f"snapshot-{day}.json", day)
    forecasts = _forecasts(snapshots / f"{day}.csv", day)
    lines = [
        f"# Laporan Market Labs | {day}",
        "",
        "## Momentum dan IHSG",
        "",
    ]
    if momentum is None:
        lines.append("Snapshot Momentum dan IHSG belum tersedia.")
    else:
        active = "Aktif" if momentum["active"] else "Nonaktif"
        lines.extend(
            [
                f"IHSG **{momentum['ihsg']:,.2f}** · MA50 **{momentum['ma50']:,.2f}**",
                "",
                f"Filter IHSG > MA50 **{active}** · {momentum['eligible']} saham memenuhi syarat",
                "",
                "| Peringkat | Saham | Skor | Return 60 sesi |",
                "| --- | --- | --- | --- |",
            ]
        )
        for rank, row in enumerate(momentum["rows"][:5], 1):
            lines.append(
                f"| {rank} | {row['code']} | {row['score']:.2f} | {row['return_60']:.2%} |"
            )

    lines.extend(["", "## Confluence", ""])
    if confluence is None:
        lines.append("Snapshot Confluence belum tersedia.")
    else:
        candidates = _candidates(confluence)
        baseline = sum(row["baseline"] for row in confluence["rows"])
        lines.extend(
            [
                f"{confluence['price_count']} saham dalam cakupan harga · "
                f"fundamental {confluence['fundamentals']} · {baseline} lolos Valuasi + Fibonacci",
                "",
                f"**{len(candidates)} saham dengan skor ≥70**",
                "",
            ]
        )
        if previous is not None:
            prior = _candidates(previous)
            entered = ", ".join(sorted(candidates.keys() - prior.keys())) or "nihil"
            dropped = ", ".join(sorted(prior.keys() - candidates.keys())) or "nihil"
            lines.extend(
                [f"Dibanding {previous_day} · masuk **{entered}** · keluar **{dropped}**", ""]
            )
        else:
            lines.extend([f"Snapshot pembanding untuk {previous_day} belum tersedia.", ""])
        if candidates:
            lines.extend(
                [
                    "| Saham | Skor | Close | Support | RSI | Arus asing positif | Lonjakan volume |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for row in sorted(candidates.values(), key=lambda r: (-r["score"], r["code"])):
                rsi = f"{row['rsi']:.1f}" if row["rsi"] is not None else "—"
                flags = [
                    "Ya" if row[key] else "—" for key in ("support", "foreign_positive", "volume")
                ]
                lines.append(
                    f"| {row['code']} | {row['score']} | {row['close']:,.2f} "
                    f"| {flags[0]} | {rsi} | {flags[1]} | {flags[2]} |"
                )

    lines.extend(["", "## Proyeksi P10 · 5 sesi", ""])
    if forecasts:
        lines.append(f"{len(forecasts)} saham dengan proyeksi P10.")
        codes = sorted(_candidates(confluence).keys() & forecasts.keys()) if confluence else []
        if codes:
            lines.extend(
                [
                    "",
                    "| Kandidat Confluence | P10 asli | P10 terkalibrasi |",
                    "| --- | --- | --- |",
                ]
            )
            for code in codes:
                row = forecasts[code]
                lines.append(
                    f"| {code} | {float(row['p10_original']):,.2f} "
                    f"| {float(row['p10_calibrated']):,.2f} |"
                )
    else:
        lines.append("Snapshot P10 belum tersedia.")

    path = snapshots / "reports" / f"{day}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return path
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(content.encode("utf-8"))
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path
