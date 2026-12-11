"""Cache in-process untuk hitungan riset yang mahal, dipakai lintas lapisan API."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

# Cache in-process untuk event study & factors overview: query panel + compute
# butuh detik-an; data harian tidak berubah intraday. Key -> (monotonic_ts, ttl, val).
_RESEARCH_CACHE: dict[str, tuple[float, float, Any]] = {}
_RESEARCH_TTL = 3600.0  # 1 jam

# Single-flight: key -> event yang dibuka begitu hitungannya selesai.
_INFLIGHT: dict[str, threading.Event] = {}
_INFLIGHT_LOCK = threading.Lock()


def _research_cache_get(key: str) -> Any | None:
    hit = _RESEARCH_CACHE.get(key)
    if hit and (time.monotonic() - hit[0]) < hit[1]:
        return hit[2]
    return None


def _research_cache_put(key: str, val: Any, ttl: float | None = None) -> None:
    """Simpan ke cache; ``ttl`` khusus untuk hitungan yang mahal & harian."""
    _RESEARCH_CACHE[key] = (time.monotonic(), ttl if ttl is not None else _RESEARCH_TTL, val)


def clear_research_cache() -> int:
    """Kosongkan cache in-process supaya menu langsung menyajikan data terbaru.

    Dipanggil serve loop tiap pipeline refresh (pra-buka / close sesi) — tanpa
    ini Sentimen & Jejak Sinyal bisa menampilkan data basi hingga 1 jam.
    """
    n = len(_RESEARCH_CACHE)
    _RESEARCH_CACHE.clear()
    return n


T = TypeVar("T")


def research_cache_once(
    key: str, compute: Callable[[], T], ttl: float | None = None, wait: float = 180.0
) -> T | None:
    """Hitung ``compute()`` sekali untuk satu key, walau banyak pemanggil bersamaan.

    Permintaan yang menemukan key sedang dihitung menunggu hasilnya, bukan
    menghitung ulang: papan dingin terukur 44-67 detik (tergantung beban saat
    itu), dan enam koneksi browser yang menghitung ulang bersamaan menahan enam
    koneksi pool (maks 10) sementara threadpool uvicorn 40, pool habis dan
    seluruh API macet.

    Gagal-terbuka: kalau yang menghitung mati atau lebih lambat dari ``wait``,
    penunggu menghitung sendiri. Bentuk keluaran tidak berubah, hanya jumlah
    hitungannya yang turun.
    """
    hit = _research_cache_get(key)
    if hit is not None:
        return hit

    with _INFLIGHT_LOCK:
        event = _INFLIGHT.get(key)
        pemilik = event is None
        if pemilik:
            event = threading.Event()
            _INFLIGHT[key] = event
    assert event is not None

    if not pemilik and event.wait(wait):
        hit = _research_cache_get(key)
        if hit is not None:
            return hit
        # kelamaan: hitung sendiri, sama seperti sebelum ada single-flight

    try:
        val = compute()
        _research_cache_put(key, val, ttl=ttl)
        return val
    finally:
        if pemilik:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(key, None)
            event.set()
