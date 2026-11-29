"""Test filter redaksi rahasia pada log."""

from __future__ import annotations

import logging

from app.core.logging import REDACTED, SecretRedactionFilter, setup_logging


def _record(message: str, *args: object) -> logging.LogRecord:
    return logging.LogRecord(
        name="uji", level=logging.INFO, pathname=__file__, lineno=1,
        msg=message, args=args, exc_info=None,
    )


def test_bearer_disensor() -> None:
    flt = SecretRedactionFilter([])
    record = _record("Authorization: Bearer abc123def456ghi789")
    flt.filter(record)
    assert "abc123def456ghi789" not in record.getMessage()
    assert REDACTED in record.getMessage()


def test_token_upcloud_disensor_tanpa_daftar() -> None:
    flt = SecretRedactionFilter([])
    record = _record("token ucat_01DQE3AJDEBFEKECFM558TGH2F dipakai")
    flt.filter(record)
    assert "ucat_01DQE3AJDEBFEKECFM558TGH2F" not in record.getMessage()


def test_token_bot_telegram_disensor() -> None:
    flt = SecretRedactionFilter([])
    record = _record("bot 123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw gagal")
    flt.filter(record)
    assert "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw" not in record.getMessage()


def test_nilai_rahasia_dari_konfigurasi_disensor() -> None:
    flt = SecretRedactionFilter(["rahasia-super-panjang-123"])
    record = _record("nilai=%s", "rahasia-super-panjang-123")
    flt.filter(record)
    assert record.getMessage() == f"nilai={REDACTED}"


def test_parameter_nama_sensitif_disensor() -> None:
    flt = SecretRedactionFilter([])
    record = _record("SESSION_SECRET=abcdefghijklmnop ADMIN_PASSWORD_HASH=$argon2id$v=19$abc")
    flt.filter(record)
    text = record.getMessage()
    assert "abcdefghijklmnop" not in text
    assert "$argon2id$v=19$abc" not in text


def test_traceback_ikut_disensor() -> None:
    flt = SecretRedactionFilter(["rahasia-panjang-sekali"])
    try:
        raise ValueError("gagal dengan rahasia-panjang-sekali")
    except ValueError:
        import sys

        record = logging.LogRecord(
            name="uji", level=logging.ERROR, pathname=__file__, lineno=1,
            msg="error", args=(), exc_info=sys.exc_info(),
        )
    flt.filter(record)
    assert record.exc_info is None
    assert "rahasia-panjang-sekali" not in (record.exc_text or "")


def test_setup_logging_memasang_filter() -> None:
    setup_logging("WARNING", ["rahasia-x-panjang"])
    root = logging.getLogger()
    assert root.level == logging.WARNING
    assert any(isinstance(f, SecretRedactionFilter) for h in root.handlers for f in h.filters)
    # Kembalikan agar test lain tidak terpengaruh.
    setup_logging("INFO", [])
