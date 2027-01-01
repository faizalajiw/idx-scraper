"""Account-scoped journal for manually executed paper positions."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from idx_scraper.watchlist_store import _env_path

from ..watchlist_identity import watchlist_owner
from ._shared import Router

route = Router()
Owner = Annotated[str | None, Depends(watchlist_owner)]
Price = Annotated[int, Field(strict=True, ge=1, le=10_000_000)]
BUY_BPS, SELL_BPS = 20, 30


def normalize_setup(value: object) -> object:
    if isinstance(value, str):
        return " ".join(value.split()) or None
    return value


SetupTag = Annotated[
    Annotated[str, Field(strict=True, max_length=40)] | None, BeforeValidator(normalize_setup)
]


class OpenPosition(BaseModel):
    id: UUID
    code: Annotated[str, Field(pattern=r"^[A-Z]{4}$")]
    lots: Annotated[int, Field(strict=True, ge=1, le=10_000)]
    entry_price: Price
    stop: Price | None = None
    target: Price | None = None
    note: Annotated[str, Field(max_length=1000)] = ""
    setup_tag: SetupTag = None

    @model_validator(mode="after")
    def check_levels(self):
        if self.stop is not None and self.stop >= self.entry_price:
            raise ValueError("Stop harus di bawah harga masuk")
        if self.target is not None and self.target <= self.entry_price:
            raise ValueError("Target harus di atas harga masuk")
        return self


class ClosePosition(BaseModel):
    exit_price: Price
    exit_note: Annotated[str, Field(max_length=1000)] = ""


class UpdateSetup(BaseModel):
    setup_tag: SetupTag


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = _env_path().with_name("paper-positions.sqlite3")
    with closing(sqlite3.connect(path, timeout=5)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS positions (
                owner TEXT NOT NULL, id TEXT NOT NULL, code TEXT NOT NULL,
                lots INTEGER NOT NULL, entry_price INTEGER NOT NULL,
                stop INTEGER, target INTEGER, note TEXT NOT NULL,
                opened_at TEXT NOT NULL, exit_price INTEGER,
                exit_note TEXT, closed_at TEXT, setup_tag TEXT, PRIMARY KEY(owner, id)
            )
        """)
        if not any(
            row["name"] == "setup_tag" for row in conn.execute("PRAGMA table_info(positions)")
        ):
            conn.execute("BEGIN IMMEDIATE")
            if not any(
                row["name"] == "setup_tag" for row in conn.execute("PRAGMA table_info(positions)")
            ):
                conn.execute("ALTER TABLE positions ADD COLUMN setup_tag TEXT")
            conn.commit()
        yield conn


def public_row(row: sqlite3.Row) -> dict:
    data = dict(row)
    data.pop("owner")
    shares = row["lots"] * 100
    data["entry_cost_cents"] = row["entry_price"] * shares * (10_000 + BUY_BPS) // 100
    data["net_pnl_cents"] = None
    if row["exit_price"] is not None:
        proceeds = row["exit_price"] * shares * (10_000 - SELL_BPS) // 100
        data["net_pnl_cents"] = proceeds - data["entry_cost_cents"]
    return data


def find(conn: sqlite3.Connection, owner: str, position_id: UUID) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM positions WHERE owner = ? AND id = ?", (owner, str(position_id))
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Posisi tidak ditemukan")
    return row


@route.get("/api/paper/positions")
def list_positions(owner: Owner) -> list[dict]:
    with connect() as conn:
        return [
            public_row(row)
            for row in conn.execute(
                "SELECT * FROM positions WHERE owner = ? ORDER BY opened_at DESC, id",
                (owner or "local",),
            )
        ]


@route.post("/api/paper/positions", status_code=201)
def open_position(payload: OpenPosition, owner: Owner) -> dict:
    account = owner or "local"
    values = payload.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            """INSERT INTO positions
               (owner,id,code,lots,entry_price,stop,target,note,opened_at,setup_tag)
               VALUES (:owner,:id,:code,:lots,:entry_price,:stop,:target,:note,:opened_at,:setup_tag)
               ON CONFLICT(owner,id) DO NOTHING""",
            dict(values, owner=account, opened_at=datetime.now(UTC).isoformat()),
        )
        row = find(conn, account, payload.id)
        if any(row[k] != value for k, value in values.items() if k != "setup_tag"):
            raise HTTPException(409, "ID posisi sudah dipakai")
        return public_row(row)


@route.put("/api/paper/positions/{position_id}/setup")
def update_setup(position_id: UUID, payload: UpdateSetup, owner: Owner) -> dict:
    account = owner or "local"
    with connect() as conn:
        conn.execute(
            "UPDATE positions SET setup_tag=? WHERE owner=? AND id=?",
            (payload.setup_tag, account, str(position_id)),
        )
        return public_row(find(conn, account, position_id))


@route.put("/api/paper/positions/{position_id}/close")
def close_position(position_id: UUID, payload: ClosePosition, owner: Owner) -> dict:
    account = owner or "local"
    with connect() as conn:
        conn.execute(
            """UPDATE positions SET exit_price=?, exit_note=?, closed_at=?
               WHERE owner=? AND id=? AND closed_at IS NULL""",
            (
                payload.exit_price,
                payload.exit_note,
                datetime.now(UTC).isoformat(),
                account,
                str(position_id),
            ),
        )
        row = find(conn, account, position_id)
        if row["exit_price"] != payload.exit_price or row["exit_note"] != payload.exit_note:
            raise HTTPException(409, "Posisi sudah ditutup")
        return public_row(row)
