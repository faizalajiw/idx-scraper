from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, HttpUrl


class FinancialFiling(BaseModel):
    id: int
    period_start: date
    period_end: date
    period_kind: Literal["q1", "h1", "9m", "annual"]
    scope: Literal["consolidated", "standalone"]
    currency: str
    audit_status: Literal["audited", "reviewed", "unaudited", "unknown"]
    published_at: datetime
    publication_precision: Literal["date", "timestamp"]
    source: Literal["idx", "issuer"]
    source_url: HttpUrl
    facts: dict[str, str]


class FinancialHistory(BaseModel):
    code: str
    filings: list[FinancialFiling]
