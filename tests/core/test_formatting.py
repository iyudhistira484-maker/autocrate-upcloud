"""Test format tampilan (Indonesia, konsisten)."""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.formatting import (
    format_bytes,
    format_credits,
    format_currency,
    format_datetime,
    format_duration,
    format_memory,
    status_hint,
    status_label,
)


def test_format_currency_gaya_indonesia() -> None:
    assert format_currency(1234.5, "USD") == "USD 1.234,50"
    assert format_currency(7.5, "EUR") == "EUR 7,50"
    assert format_currency(0, "USD") == "USD 0,00"
    assert format_currency(None) == "—"


def test_format_currency_locale_lain() -> None:
    assert format_currency(1234.5, "USD", locale="en-US") == "USD 1,234.50"


def test_format_credits_tidak_diketahui() -> None:
    assert format_credits(None) == "Tidak diketahui"
    assert format_credits(42.5, "USD") == "USD 42,50"


def test_format_datetime_wib() -> None:
    value = datetime(2026, 11, 29, 7, 5, tzinfo=timezone.utc)
    assert format_datetime(value, tz="Asia/Jakarta") == "29 Nov 2026, 14:05 WIB"
    assert format_datetime(value, tz="Asia/Jakarta", with_seconds=True) == "29 Nov 2026, 14:05:00 WIB"


def test_format_datetime_none_dan_naive() -> None:
    assert format_datetime(None) == "—"
    naive = datetime(2026, 1, 2, 3, 4)
    assert "Jan 2026" in format_datetime(naive)


def test_format_datetime_zona_tidak_dikenal_tidak_melempar() -> None:
    value = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    assert format_datetime(value, tz="Bukan/Zona") .startswith("2 Jan 2026")


def test_format_bytes() -> None:
    assert format_bytes(0) == "0 B"
    assert format_bytes(1024) == "1,0 KB"
    assert format_bytes(1536) == "1,5 KB"
    assert format_bytes(1024**3) == "1,0 GB"
    assert format_bytes(None) == "—"


def test_format_memory() -> None:
    assert format_memory(1024) == "1 GB"
    assert format_memory(4096) == "4 GB"
    assert format_memory(1536) == "1,5 GB"
    assert format_memory(0) == "—"


def test_format_duration() -> None:
    assert format_duration(45) == "45 detik"
    assert format_duration(120) == "2 menit"
    assert format_duration(125) == "2 menit 5 detik"
    assert format_duration(3700) == "1 jam 1 menit"
    assert format_duration(-3) == "0 detik"


def test_status_selalu_punya_teks() -> None:
    for state in ("started", "stopped", "maintenance", "error", "pending_delete"):
        assert status_label(state) != state
        assert status_hint(state)
    assert status_label("tidak-dikenal") == "tidak-dikenal"
