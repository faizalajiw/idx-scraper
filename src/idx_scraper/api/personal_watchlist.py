"""Persistent Watchlist tickers scoped to a verified account."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager

from idx_scraper.watchlist_store import _env_path


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    path = _env_path().with_name("personal-watchlists.sqlite3")
    with closing(sqlite3.connect(path, timeout=5)) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS watchlists (
                owner TEXT PRIMARY KEY,
                codes TEXT NOT NULL
            )
        """)
        yield conn


def _read(conn: sqlite3.Connection, owner: str) -> list[str]:
    row = conn.execute("SELECT codes FROM watchlists WHERE owner = ?", (owner,)).fetchone()
    return list(json.loads(row[0])) if row else []


def read(owner: str) -> list[str]:
    with _connect() as conn:
        return _read(conn, owner)


def change(
    owner: str,
    *,
    add: tuple[str, ...] = (),
    remove: str | None = None,
    replace: list[str] | None = None,
) -> list[str]:
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = _read(conn, owner)
        if remove is not None:
            current.remove(remove)
        updated = replace if replace is not None else list(dict.fromkeys([*current, *add]))
        conn.execute(
            """INSERT INTO watchlists (owner, codes) VALUES (?, ?)
               ON CONFLICT (owner) DO UPDATE SET codes = excluded.codes""",
            (owner, json.dumps(updated)),
        )
        return updated
