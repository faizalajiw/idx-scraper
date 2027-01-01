"""Unit tests: health-check data EOD (expected trading date + evaluasi keterlambatan)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from idx_scraper.health import (
    EodHealth,
    FieldCoverage,
    evaluate_field_coverage,
    evaluate_health,
    expected_trading_date,
    format_field_coverage_message,
    format_health_message,
    parse_holidays,
)

WIB = timezone(timedelta(hours=7))


def _wib(y, m, d, hh=0, mm=0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=WIB)


# --------------------------------------------------------------------------- #
# expected_trading_date
# --------------------------------------------------------------------------- #


def test_exchange_calendar_rollover(monkeypatch):
    monkeypatch.setenv("IDX_HOLIDAYS", "2026-12-25")
    assert date(2026, 12, 25) in parse_holidays()
    assert len({d for d in parse_holidays() if d.year == 2027}) == 20
    assert expected_trading_date(_wib(2027, 1, 2)) == date(2026, 12, 30)
    assert expected_trading_date(_wib(2027, 1, 5)) == date(2027, 1, 4)
    assert expected_trading_date(_wib(2027, 2, 5)) == date(2027, 2, 4)
    assert expected_trading_date(_wib(2027, 3, 15)) == date(2027, 3, 5)
    assert expected_trading_date(_wib(2027, 3, 16)) == date(2027, 3, 16)


def test_weekday_is_itself():
    mon = _wib(2026, 10, 5)  # Senin
    assert mon.weekday() == 0
    assert expected_trading_date(mon, holidays=set()) == date(2026, 10, 5)


def test_saturday_falls_back_to_friday():
    sat = _wib(2026, 10, 10)
    assert sat.weekday() == 5
    assert expected_trading_date(sat, holidays=set()) == date(2026, 10, 9)


def test_sunday_falls_back_to_friday():
    sun = _wib(2026, 10, 11)
    assert sun.weekday() == 6
    assert expected_trading_date(sun, holidays=set()) == date(2026, 10, 9)


def test_holiday_skips_to_previous_weekday():
    # Senin libur -> hari bursa terakhir = Jumat sebelumnya.
    mon = _wib(2026, 10, 5)
    assert expected_trading_date(mon, holidays={date(2026, 10, 5)}) == date(2026, 10, 2)


def test_holiday_chain_skips_weekend():
    # Kamis & Jumat libur -> mundur ke Rabu.
    fri = _wib(2026, 10, 9, 9, 0)
    holidays = {date(2026, 10, 8), date(2026, 10, 9)}
    assert expected_trading_date(fri, holidays=holidays) == date(2026, 10, 7)


# --------------------------------------------------------------------------- #
# parse_holidays
# --------------------------------------------------------------------------- #


def test_parse_holidays_ignores_garbage():
    out = parse_holidays("2026-12-25, bukan-tanggal ,2027-01-01,,")
    assert out == {date(2026, 12, 25), date(2027, 1, 1)}


def test_parse_holidays_empty():
    assert parse_holidays("") == set()


# --------------------------------------------------------------------------- #
# evaluate_health
# --------------------------------------------------------------------------- #


def test_complete_data_is_ok():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 5),
        index_latest=date(2026, 10, 5),
        now=_wib(2026, 10, 5, 17, 5),
    )
    assert h.ok and not h.overdue
    assert h.missing == []


def test_missing_after_deadline_is_overdue():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 5),
        now=_wib(2026, 10, 5, 17, 35),
    )
    assert h.overdue and not h.ok
    assert len(h.missing) == 1 and "saham" in h.missing[0]
    assert not h.in_window


def test_missing_di_jendela_terbit_belum_dianggap_telat():
    """17:20: IDX baru menerbitkan ringkasan EOD per saham sekitar 17:13-17:16.

    Sebelum ini tenggatnya 16:00, jadi alarm ``health_eod`` berbunyi TELAT tiap
    hari bursa (6 dari 6 sesi di ``_serve.log``) sementara ringkasan per sahamnya
    memang belum terbit di mana pun. Alarm yang selalu berbunyi adalah alarm yang
    diabaikan.
    """
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 2),
        now=_wib(2026, 10, 5, 17, 20),
    )
    assert not h.overdue and h.ok
    assert len(h.missing) == 2  # tetap dilaporkan, cuma belum "telat"
    assert h.in_window


def test_missing_tepat_di_menit_tenggat_dianggap_telat():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 5),
        now=_wib(2026, 10, 5, 17, 30),
    )
    assert h.overdue and not h.in_window


def test_missing_before_deadline_is_not_overdue():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 2),
        now=_wib(2026, 10, 5, 9, 30),
    )
    assert not h.overdue and h.ok
    assert len(h.missing) == 2  # tetap dilaporkan, cuma belum "telat"


def test_missing_on_weekend_not_overdue():
    h = evaluate_health(
        expected=date(2026, 10, 9),
        stocks_latest=date(2026, 10, 8),
        index_latest=date(2026, 10, 9),
        now=_wib(2026, 10, 10, 20, 0),  # Sabtu malam
    )
    assert not h.overdue


def test_sesi_jumat_yang_hilang_di_akhir_pekan_bukan_in_window():
    """Sabtu: sesi Jumat yang belum masuk bukan "sedang berjalan" - itu tertinggal.

    ``in_window`` hanya untuk sesi yang tanggalnya HARI INI dan jamnya belum
    lewat tenggat; tanpa syarat tanggal itu, sesi Jumat yang hilang akan terbaca
    "menunggu terbit" sepanjang akhir pekan.
    """
    h = evaluate_health(
        expected=date(2026, 10, 9),
        stocks_latest=date(2026, 10, 8),
        index_latest=date(2026, 10, 8),
        now=_wib(2026, 10, 10, 10, 0),  # Sabtu pagi
    )
    assert not h.overdue and not h.in_window


def test_index_only_missing_is_overdue():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 5),
        index_latest=None,
        now=_wib(2026, 10, 5, 18, 0),
    )
    assert h.overdue
    assert any("IHSG" in m for m in h.missing)


def test_custom_deadline_hour():
    h = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 2),
        now=_wib(2026, 10, 5, 16, 30),
        deadline_hour=16,
    )
    assert h.overdue


def test_custom_deadline_minute():
    """Tenggat presisi menit: 17:44 belum, 17:45 sudah (jadwal alarm di :45)."""
    belum = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 5),
        now=_wib(2026, 10, 5, 17, 44),
        deadline_hour=17,
        deadline_minute=45,
    )
    assert not belum.overdue

    lewat = evaluate_health(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 5),
        now=_wib(2026, 10, 5, 17, 45),
        deadline_hour=17,
        deadline_minute=45,
    )
    assert lewat.overdue


def test_tertinggal_beberapa_sesi_bukan_in_window():
    """Senin pagi dengan data terbaru sepuluh hari lalu: tertinggal, bukan menunggu.

    "Belum jatuh tenggat" hanya memaafkan sesi yang tertinggal SATU sesi - kalau
    data terbarunya lebih tua dari sesi sebelumnya, itu kerusakan sejak berhari
    hari, bukan tengah hari yang normal.
    """
    h = evaluate_health(
        expected=date(2026, 10, 19),
        stocks_latest=date(2026, 10, 9),
        index_latest=date(2026, 10, 9),
        now=_wib(2026, 10, 19, 9, 0),
    )
    assert not h.overdue and not h.in_window


# --------------------------------------------------------------------------- #
# format_health_message
# --------------------------------------------------------------------------- #


def test_message_mentions_expected_date_and_fix():
    h = EodHealth(
        expected=date(2026, 10, 5),
        stocks_latest=date(2026, 10, 2),
        index_latest=date(2026, 10, 2),
        checked_at=_wib(2026, 10, 5, 17, 0),
        missing=["saham EOD (terbaru 2026-10-02)"],
        overdue=True,
    )
    msg = format_health_message(h)
    assert "2026-10-05" in msg
    assert "idx eod" in msg
    assert "idx serve" in msg


# --------------------------------------------------------------------------- #
# evaluate_field_coverage  (cakupan kolom foreign_* per sesi)
# --------------------------------------------------------------------------- #


def test_cakupan_penuh_ok():
    rows = [(date(2026, 10, 5), 958, 958), (date(2026, 10, 6), 956, 956)]
    c = evaluate_field_coverage(rows)
    assert c.ok and c.checked == 2 and c.troublemakers == [] and c.worst_pct == 100.0


def test_satu_sesi_timpang_dilaporkan_dengan_tanggalnya():
    rows = [(date(2026, 10, 5), 958, 958), (date(2026, 10, 6), 956, 41)]
    c = evaluate_field_coverage(rows)
    assert not c.ok
    assert c.troublemakers == ["2026-10-06 (41/956, 4.3%)"]
    assert c.worst_pct == 4.3


def test_tanpa_data_dianggap_ok_tapi_dilaporkan_kosong():
    c = evaluate_field_coverage([])
    assert c.ok and c.checked == 0


def test_jendela_membatasi_jumlah_sesi_yang_dicek():
    rows = [(date(2026, 10, d), 100, 100) for d in range(1, 6)]
    assert evaluate_field_coverage(rows, sessions=3).checked == 3


def test_jendela_memakai_sesi_terakhir_bukan_pertama():
    """Jendela wajib mengambil ``sessions`` sesi TERBARU.

    Kalau slice-nya berbalik jadi ``rows[:sessions]``, kerusakan yang hanya ada
    di sesi terbaru lolos tanpa alarm — persis kegagalan yang penjaga ini ada
    untuk mencegah. Baris lama di sini dibuat utuh semua supaya satu-satunya
    pelanggar yang sah adalah sesi terbaru.
    """
    rows = [
        (date(2026, 10, 1), 100, 100),
        (date(2026, 10, 2), 100, 100),
        (date(2026, 10, 3), 100, 100),
        (date(2026, 10, 6), 100, 0),
    ]
    c = evaluate_field_coverage(rows, sessions=2)
    assert c.troublemakers == ["2026-10-06 (0/100, 0.0%)"]
    assert c.ok is False


def test_pesan_menyebut_tanggal_dan_skrip_perbaikan():
    c = FieldCoverage(checked=1, troublemakers=["2026-07-14 (0/965, 0.0%)"], worst_pct=0.0)
    msg = format_field_coverage_message(c)
    assert "2026-07-14" in msg and "repair_foreign_flow" in msg
