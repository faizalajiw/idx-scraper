"""Konversi nilai mentah ke angka Python, satu aturan untuk seluruh paket.

Tujuh salinan ``_num`` lama berbeda perilaku: sebagian menerima string berkoma,
sebagian menolak ``bool``, sebagian membulatkan. Modul ini satu-satunya tempat
aturan itu hidup.

``None``, ``""``, ``"-"``, ``bool``, dan non-finit menjadi ``None``. Format
Indonesia ``"1.234,5"`` dan format IDX ``"1,234,567.89"`` sama-sama diterima.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any


def _normalize(value: Any) -> str | None:
    """Teks angka tanpa pemisah ribuan, atau None bila kosong/sentinel."""
    if value is None or isinstance(value, bool):
        return None
    try:
        text = str(value).strip()
    except (TypeError, ValueError):
        return None
    if not text or text == "-":
        return None

    last_dot = text.rfind(".")
    last_comma = text.rfind(",")
    if last_dot >= 0 and last_comma >= 0:
        # Pemisah yang muncul terakhir adalah desimal.
        if last_dot < last_comma:
            return text.replace(".", "").replace(",", ".")
        return text.replace(",", "")
    if last_comma >= 0:
        # "2,000" ribuan; "12,5" desimal.
        if text.count(",") == 1 and len(text) - last_comma - 1 != 3:
            return text.replace(",", ".")
        return text.replace(",", "")
    return text


def as_float(value: Any) -> float | None:
    """Float finit atau None; string berformat IDX maupun Indonesia diterima."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        return float(value)
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None

    text = _normalize(value)
    if text is None:
        return None
    try:
        out = float(text)
    except ValueError:
        return None
    return out if math.isfinite(out) else None


def as_int(value: Any) -> int | None:
    """Integer atau None; pecahan dipotong ke arah nol (lot tidak dibulatkan naik)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    hasil = as_float(value)
    return None if hasil is None else int(hasil)


def as_decimal(value: Any) -> Decimal | None:
    """Decimal finit atau None; presisi string dipertahankan apa adanya."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value)) if math.isfinite(value) else None

    text = _normalize(value)
    if text is None:
        return None
    try:
        out = Decimal(text)
    except InvalidOperation:
        return None
    return out if out.is_finite() else None
