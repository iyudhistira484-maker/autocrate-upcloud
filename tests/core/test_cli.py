"""Perintah CLI: hash-password, gen-secret, check-config, db-init."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from app.core import cli
from app.web.security import verify_password


def _stdin(text: str) -> None:
    sys.stdin = io.StringIO(text)


def test_hash_password_mencetak_hash_yang_valid(monkeypatch, capsys) -> None:
    _stdin("rahasia-panjang-123\n")
    code = cli.main(["hash-password", "--no-confirm"])
    out = capsys.readouterr().out.strip()
    assert code == 0
    assert out.startswith("$argon2id$")
    assert verify_password(out, "rahasia-panjang-123") is True
    assert verify_password(out, "salah-sekali") is False


def test_hash_password_menolak_password_pendek(monkeypatch, capsys) -> None:
    _stdin("pendek\n")
    assert cli.main(["hash-password", "--no-confirm"]) == 2
    assert "minimal 10 karakter" in capsys.readouterr().err


def test_hash_password_menolak_spasi_di_tepi(capsys) -> None:
    _stdin(" rahasia-panjang-123 \n")
    assert cli.main(["hash-password", "--no-confirm"]) == 2


def test_gen_secret_cukup_panjang(capsys) -> None:
    assert cli.main(["gen-secret"]) == 0
    value = capsys.readouterr().out.split()[0]
    assert len(value) >= 32
    assert len(set(value)) > 10


def test_check_config_menyembunyikan_rahasia(monkeypatch, capsys) -> None:
    token = "ucat_sangat_rahasia_1234567890"
    monkeypatch.setenv("UPCLOUD_API_TOKEN", token)
    monkeypatch.setenv("SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:abcdefghijklmnopqrstuvwxyz012345")
    monkeypatch.setenv("ALLOWED_TELEGRAM_IDS", "111,222")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        cli.main(["check-config"])
    finally:
        get_settings.cache_clear()
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert token not in output
    assert "123456:abcdefghijklmnopqrstuvwxyz012345" not in output
    assert "x" * 40 not in output
    assert "terisi" in output or "kosong" in output
    assert "2 ID" in output


def test_check_config_melaporkan_masalah(monkeypatch, capsys) -> None:
    for name in ("UPCLOUD_API_TOKEN", "TELEGRAM_BOT_TOKEN", "SESSION_SECRET", "ALLOWED_TELEGRAM_IDS"):
        monkeypatch.delenv(name, raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        code = cli.main(["check-config"])
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert code == 1
    assert "Masalah yang harus diperbaiki" in out
    assert "SESSION_SECRET minimal 32 karakter" in out


def test_db_init_membuat_tabel(tmp_path: Path, monkeypatch, capsys) -> None:
    target = tmp_path / "baru" / "app.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{target}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        assert cli.main(["db-init"]) == 0
    finally:
        get_settings.cache_clear()
    assert target.exists()
    assert "Tabel siap" in capsys.readouterr().out


def test_parser_menolak_perintah_tidak_dikenal() -> None:
    with pytest.raises(SystemExit):
        cli.main(["tidak-ada"])


def test_parser_tanpa_perintah_menampilkan_bantuan() -> None:
    with pytest.raises(SystemExit):
        cli.main([])
