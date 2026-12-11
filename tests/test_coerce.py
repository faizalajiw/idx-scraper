"""Unit tests: konversi angka mentah ke float/int/Decimal (coerce)."""

from __future__ import annotations

import math
from decimal import Decimal

import pytest

from idx_scraper.coerce import as_decimal, as_float, as_int

KOSONG = [None, "", "   ", "-", True, False]


@pytest.mark.parametrize("value", KOSONG)
def test_nilai_kosong_dan_bool_jadi_none(value):
    assert as_float(value) is None
    assert as_int(value) is None
    assert as_decimal(value) is None


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, "nan", "inf", "-inf"])
def test_non_finit_jadi_none(value):
    assert as_float(value) is None
    assert as_int(value) is None
    assert as_decimal(value) is None


def test_format_indonesia_ribuan_dan_koma():
    assert as_float("1.234,5") == 1234.5
    assert as_float("12,5") == 12.5
    assert as_decimal("1.234,5") == Decimal("1234.5")


def test_format_idx_ribuan_dan_titik():
    assert as_float("1,234,567") == 1_234_567.0
    assert as_float("9,876,543.21") == 9_876_543.21
    assert as_float("2,000") == 2000.0
    assert as_float("1,000.50") == 1000.5


def test_int_dipotong_ke_arah_nol():
    assert as_int("3.7") == 3
    assert as_int(3.9) == 3
    assert as_int(-2.9) == -2
    assert as_int("1,234,567") == 1_234_567


def test_decimal_mempertahankan_presisi_string():
    assert as_decimal("0.1") == Decimal("0.1")
    assert as_decimal("1,234.5") == Decimal("1234.5")
    assert as_float("bukan angka") is None
    assert as_decimal("bukan angka") is None
