"""Unit tests: zona waktu WIB terpusat (timeutil)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from idx_scraper.timeutil import WIB, now_wib, to_wib


def test_wib_bergeser_tujuh_jam():
    assert WIB.utcoffset(None) == timedelta(hours=7)


def test_now_wib_memakai_zona_wib():
    sekarang = now_wib()
    assert sekarang.tzinfo is WIB
    assert sekarang.utcoffset() == timedelta(hours=7)


def test_to_wib_menempelkan_zona_pada_datetime_naive():
    naive = datetime(2026, 1, 15, 9, 30)
    hasil = to_wib(naive)
    assert hasil.tzinfo is WIB
    assert hasil.hour == 9


def test_to_wib_mengonversi_dari_utc():
    utc = datetime(2026, 1, 15, 2, 30, tzinfo=UTC)
    hasil = to_wib(utc)
    assert hasil == datetime(2026, 1, 15, 9, 30, tzinfo=WIB)
    assert hasil.hour == 9
