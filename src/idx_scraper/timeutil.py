"""Waktu Indonesia Barat (UTC+7) — satu definisi untuk seluruh paket."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))


def now_wib() -> datetime:
    """Waktu sekarang, sadar zona WIB."""
    return datetime.now(WIB)


def to_wib(value: datetime) -> datetime:
    """Pindahkan ``value`` ke WIB; datetime naive dianggap sudah WIB."""
    if value.tzinfo is None:
        return value.replace(tzinfo=WIB)
    return value.astimezone(WIB)
