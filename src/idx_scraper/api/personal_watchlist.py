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


def _alert_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_alerts (
            owner TEXT NOT NULL,
            code TEXT NOT NULL,
            level REAL NOT NULL,
            direction TEXT NOT NULL,
            PRIMARY KEY (owner, code)
        )
    """)


def read_price_alerts(owner: str | None) -> dict[str, dict]:
    with _connect() as conn:
        _alert_table(conn)
        rows = conn.execute(
            "SELECT code, level, direction FROM price_alerts WHERE owner = ?", (owner or "local",)
        )
        return {code: {"level": level, "direction": direction} for code, level, direction in rows}


def set_price_alert(owner: str | None, code: str, level: float, direction: str) -> bool:
    with _connect() as conn:
        _alert_table(conn)
        conn.execute("BEGIN IMMEDIATE")
        if owner is not None and code not in _read(conn, owner):
            return False
        conn.execute(
            """INSERT INTO price_alerts (owner, code, level, direction) VALUES (?, ?, ?, ?)
               ON CONFLICT (owner, code) DO UPDATE
               SET level = excluded.level, direction = excluded.direction""",
            (owner or "local", code, level, direction),
        )
        return True


def delete_price_alert(owner: str | None, code: str) -> None:
    with _connect() as conn:
        _alert_table(conn)
        conn.execute(
            "DELETE FROM price_alerts WHERE owner = ? AND code = ?", (owner or "local", code)
        )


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
