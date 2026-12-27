from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from . import db
from .timeutil import WIB

Metric = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Amount = Annotated[Decimal, Field(max_digits=38, decimal_places=8, allow_inf_nan=False)]
FIRST_PERIOD_END = date(2025, 1, 1)


class Filing(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Z0-9]{4}$")]
    period_start: date
    period_end: date
    period_kind: Literal["q1", "h1", "9m", "annual"]
    scope: Literal["consolidated", "standalone"]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
    audit_status: Literal["audited", "reviewed", "unaudited", "unknown"]
    published_on: date | None = None
    published_at: AwareDatetime | None = None
    source: Literal["idx", "issuer"]
    source_url: HttpUrl
    facts: Annotated[dict[Metric, Amount], Field(min_length=1)]

    @model_validator(mode="after")
    def check_dates_and_source(self) -> Self:
        if self.period_end <= self.period_start:
            raise ValueError("Periode akhir harus sesudah periode awal")
        if (self.published_on is None) == (self.published_at is None):
            raise ValueError("Isi tepat satu dari published_on atau published_at")
        if self.publication_time.astimezone(WIB).date() < self.period_end:
            raise ValueError("Tanggal publikasi mendahului akhir periode")
        if (
            self.source_url.scheme != "https"
            or self.source_url.username
            or self.source_url.password
        ):
            raise ValueError("URL dokumen harus HTTPS tanpa kredensial")
        if self.source == "idx":
            host = self.source_url.host or ""
            if host != "idx.co.id" and not host.endswith(".idx.co.id"):
                raise ValueError("Dokumen dengan sumber idx harus memakai domain idx.co.id")
        return self

    @property
    def publication_time(self) -> datetime:
        if self.published_at is not None:
            return self.published_at.astimezone(UTC)
        assert self.published_on is not None
        return datetime.combine(self.published_on, time.max, WIB).astimezone(UTC)

    @property
    def publication_precision(self) -> str:
        return "timestamp" if self.published_at is not None else "date"


def _canonical_amount(value: Decimal) -> str:
    if not value:
        return "0"
    whole, point, fraction = format(value, "f").partition(".")
    return (whole + point + fraction.rstrip("0")).rstrip(".")


def _content_hash(report: Filing) -> str:
    payload = report.model_dump(mode="json", exclude={"published_on", "published_at", "facts"})
    payload["published_at"] = report.publication_time.isoformat()
    payload["publication_precision"] = report.publication_precision
    payload["facts"] = {key: _canonical_amount(value) for key, value in report.facts.items()}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def import_filings(payload: bytes) -> tuple[int, int]:
    reports = TypeAdapter(list[Filing]).validate_json(payload)
    if not reports:
        raise ValueError("Berkas impor tidak berisi laporan")
    if any(report.period_end < FIRST_PERIOD_END for report in reports):
        raise ValueError(f"Impor hanya menerima periode yang berakhir mulai {FIRST_PERIOD_END}")
    inserted = 0
    with db.connect(autocommit=False) as conn, conn.cursor() as cur:
        cur.execute("select pg_advisory_xact_lock(hashtext('research.financial_filings'))")
        for report in reports:
            identity = (
                report.code,
                report.period_start,
                report.period_end,
                report.period_kind,
                report.scope,
                report.publication_time,
            )
            if cur.execute(
                """select 1 from research.financial_filings
                   where (code, period_start, period_end, period_kind, scope) = (%s,%s,%s,%s,%s)
                     and (published_at at time zone 'Asia/Jakarta')::date = %s
                     and publication_precision <> %s limit 1""",
                (
                    *identity[:-1],
                    report.publication_time.astimezone(WIB).date(),
                    report.publication_precision,
                ),
            ).fetchone():
                raise ValueError(
                    f"Urutan publikasi {report.code} pada hari yang sama memerlukan waktu resmi"
                )
            digest = _content_hash(report)
            cur.execute(
                """insert into research.financial_filings
                   (code, period_start, period_end, period_kind, scope, published_at,
                    currency, audit_status, publication_precision, source, source_url, content_hash)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   on conflict (code, period_start, period_end, period_kind, scope, published_at)
                   do nothing returning id""",
                (
                    *identity,
                    report.currency,
                    report.audit_status,
                    report.publication_precision,
                    report.source,
                    str(report.source_url),
                    digest,
                ),
            )
            created = cur.fetchone()
            if created is None:
                cur.execute(
                    """select content_hash from research.financial_filings
                       where (code, period_start, period_end, period_kind, scope, published_at)
                           = (%s,%s,%s,%s,%s,%s)""",
                    identity,
                )
                existing = cur.fetchone()
                if existing is None or existing[0] != digest:
                    raise ValueError(
                        f"Publikasi {report.code} {report.period_end} sudah ada dengan isi berbeda"
                    )
                continue
            cur.executemany(
                """insert into research.financial_facts (filing_id, metric, value)
                   values (%s, %s, %s)""",
                [(created[0], key, value) for key, value in report.facts.items()],
            )
            inserted += 1
    return inserted, len(reports) - inserted


def history(
    code: str,
    public_as_of: datetime,
    recorded_as_of: datetime | None = None,
    *,
    period_end_from: date = FIRST_PERIOD_END,
) -> list[dict]:
    if public_as_of.utcoffset() is None or (
        recorded_as_of is not None and recorded_as_of.utcoffset() is None
    ):
        raise ValueError("Waktu untuk membaca histori harus memiliki zona waktu")
    with db.connect(dict_rows=True) as conn:
        rows = conn.execute(
            """select f.id, f.code, f.period_start, f.period_end, f.period_kind, f.scope,
                      f.currency, f.audit_status, f.published_at, f.publication_precision,
                      f.recorded_at, f.source, f.source_url,
                      (select jsonb_object_agg(metric, value::text) from research.financial_facts
                       where filing_id = f.id) as facts
               from research.financial_filings_as_of(
                   %s, %s, coalesce(%s::timestamptz, 'infinity')
               ) f
               where f.period_end >= %s
               order by f.period_end desc, f.period_start desc, f.period_kind, f.scope""",
            (code.strip().upper(), public_as_of, recorded_as_of, period_end_from),
        ).fetchall()
    return rows
