from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class ValueScreenRow(BaseModel):
    code: str
    name: str
    sector: str
    industry: str
    close: float
    ratio_type: Literal["PER", "PBV"]
    ratio: float
    industry_median: float
    roe_pct: float | None
    report_date: date
    fib_low: float
    fib_high: float
    swing_low_date: date
    swing_high_date: date


class BreakoutConfirmation(BaseModel):
    date: date
    side: Literal["up", "down"]
    volume_ratio: float | None
    momentum_pct: float | None
    sector_edge_pp: float | None
    passed: int
    available: int


FalseBreakoutReason = Literal[
    "close_inside",
    "weak_volume",
    "weak_momentum",
    "weak_sector",
    "near_level",
    "wick_rejection",
]


class FalseBreakout(BaseModel):
    status: Literal["failed", "late_failed", "risk"]
    date: date
    confirmed: date
    side: Literal["up", "down"]
    sessions_after: int
    level: float
    close_price: float
    distance_pct: float
    reclaimed: bool = False
    reasons: list[FalseBreakoutReason] = Field(default_factory=list)


class ResearchStock(BaseModel):
    breakout_confirmation: dict[str, BreakoutConfirmation] = Field(default_factory=dict)
    false_breakout: dict[str, FalseBreakout] = Field(default_factory=dict)
    confluence_scores: dict[str, int] = Field(default_factory=dict)
    pennants: list[dict] = Field(default_factory=list)
    flags: list[dict] = Field(default_factory=list)
    formations: list[dict] = Field(default_factory=list)
    roundings: list[dict] = Field(default_factory=list)
    triples: list[dict] = Field(default_factory=list)
    cups: list[dict] = Field(default_factory=list)
    shoulders: list[dict] = Field(default_factory=list)
    broadenings: list[dict] = Field(default_factory=list)
    channels: list[dict] = Field(default_factory=list)
    wedges: list[dict] = Field(default_factory=list)
    triangles: list[dict] = Field(default_factory=list)
    rectangles: list[dict] = Field(default_factory=list)
    doubles: list[dict] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    checks: dict[str, bool | None] = Field(default_factory=dict)
    flow: str | None = None
    net: float | None = None
    share: float | None = None
    volume_ratio: float | None = None
    value_ratio: float | None = None
    code: str
    name: str
    sector: str
    industry: str
    close: float
    change: float | None
    percent: float | None
    value: float | None
    median_value_20: float | None = None
    ratio_type: Literal["PER", "PBV"]
    ratio: float | None
    per: float | None
    pbv: float | None
    industry_median: float | None
    discount: float | None
    roe_pct: float | None
    report_date: date | None
    valuation: Literal["cheap", "fair", "expensive"] | None
    support: float | None
    resistance: float | None
    fib_low: float | None = None
    fib_high: float | None = None
    swing_low_date: date | None = None
    swing_high_date: date | None = None
    levels: dict[str, float] = Field(default_factory=dict)
    position: Literal["inside", "below", "above"] | None = None
    retracement: float | None = None
    distance: float | None = None


class IntradayQuote(BaseModel):
    stale: bool = False
    price: float
    percent: float | None
    captured_at: datetime


class ValueScreenResponse(BaseModel):
    rotation: list[dict] = Field(default_factory=list)
    intraday: dict[str, IntradayQuote] = Field(default_factory=dict)
    price_date: date | None
    fundamentals_date: date | None
    fundamentals_source: str
    stock_count: int
    comparable_count: int
    sectors: list[str]
    rows: list[ValueScreenRow]
    universe: list[ResearchStock] = Field(default_factory=list)
