"""Snapshot bulanan EPS, nilai buku, dan klasifikasi emiten dari IDX."""

from __future__ import annotations

from datetime import date
from typing import NamedTuple

from . import db
from .client import IDXClient
from .coerce import as_float

SOURCE_URL = (
    "https://www.idx.co.id/id/data-pasar/laporan-statistik/digital-statistic/monthly/"
    "financial-report-and-ratio-of-listed-companies/financial-data-and-ratio"
)

DDL = """
create table if not exists research.idx_fundamentals (
    snapshot_date date not null,
    code text not null,
    name text not null,
    sector text not null,
    industry text not null,
    is_bank boolean not null,
    report_date date,
    eps_ttm double precision,
    book_per_share double precision,
    roe_pct double precision,
    imported_at timestamptz not null default now(),
    primary key (snapshot_date, code)
)
"""


class FundamentalRow(NamedTuple):
    code: str
    name: str
    sector: str
    industry: str
    is_bank: bool
    report_date: date | None
    eps_ttm: float | None
    book_per_share: float | None
    roe_pct: float | None


def _report_date(value: object, snapshot: date) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        period = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return period if period <= snapshot else None


def parse_snapshot(payload: object, snapshot: date) -> list[FundamentalRow]:
    if not isinstance(payload, dict):
        raise ValueError("IDX tidak mengembalikan snapshot fundamental")
    data, meta = payload.get("data"), payload.get("meta")
    if not isinstance(data, list) or not data or not isinstance(meta, dict):
        raise ValueError(f"Snapshot IDX {snapshot:%Y-%m} belum tersedia")
    if len(data) != meta.get("totalItems"):
        raise ValueError("Jumlah baris fundamental IDX tidak lengkap")

    rows: dict[str, FundamentalRow] = {}
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Format baris fundamental IDX tidak dikenal")
        code = str(item.get("code") or "").strip().upper()
        if not code or code in rows:
            raise ValueError("Snapshot IDX berisi kode emiten kosong atau ganda")
        rows[code] = FundamentalRow(
            code,
            str(item.get("stockName") or code).strip(),
            str(item.get("sector") or "").strip(),
            str(item.get("industry") or "").strip(),
            item.get("subSectorCode") == "G1",
            _report_date(item.get("fsDate"), snapshot),
            as_float(item.get("eps")),
            as_float(item.get("bookValue")),
            as_float(item.get("roe")),
        )
    if not any(row.report_date and (row.eps_ttm or row.book_per_share) for row in rows.values()):
        raise ValueError("Snapshot IDX tidak berisi nilai fundamental yang dapat dipakai")
    return list(rows.values())


def refresh_snapshot(snapshot: date) -> int:
    client = IDXClient()
    try:
        payload = client._get_json(
            "/primary/DigitalStatistic/GetApiDataPaginated"
            f"?urlName=LINK_FINANCIAL_DATA_RATIO&periodYear={snapshot.year}"
            f"&periodMonth={snapshot.month}&periodType=monthly"
            "&isPrint=False&cumulative=false&pageNumber=1&pageSize=2000"
        )
    finally:
        client.close()
    rows = parse_snapshot(payload, snapshot)

    with db.connect(autocommit=False) as conn, conn.cursor() as cur:
        cur.execute("select pg_advisory_xact_lock(hashtext('research.idx_fundamentals'))")
        cur.execute(DDL)
        cur.execute("delete from research.idx_fundamentals where snapshot_date = %s", (snapshot,))
        cur.executemany(
            """insert into research.idx_fundamentals
                   (snapshot_date, code, name, sector, industry, is_bank,
                    report_date, eps_ttm, book_per_share, roe_pct)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(snapshot, *row) for row in rows],
        )
    return len(rows)
