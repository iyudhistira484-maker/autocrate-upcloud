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


# ---------------------------------------------------------------------------
# check-config --env-file (dipakai instalasi systemd)
# ---------------------------------------------------------------------------
def _env_file(tmp_path: Path, isi: str) -> Path:
    path = tmp_path / "autocrate.env"
    path.write_text(isi)
    return path


def test_check_config_membaca_env_file(tmp_path, monkeypatch, capsys) -> None:
    """Konfigurasi systemd ada di /etc/autocrate/autocrate.env, bukan .env."""
    for key in (
        "UPCLOUD_API_TOKEN",
        "TELEGRAM_BOT_TOKEN",
        "ALLOWED_TELEGRAM_IDS",
        "ADMIN_PASSWORD_HASH",
        "SESSION_SECRET",
        "ALLOWED_HOSTS",
    ):
        monkeypatch.delenv(key, raising=False)
    path = _env_file(
        tmp_path,
        "\n".join(
            [
                "# komentar harus diabaikan",
                "UPCLOUD_API_TOKEN=ucat_verifikasi_1234567890",
                "TELEGRAM_BOT_TOKEN=42:TOKENUJI",
                "ALLOWED_TELEGRAM_IDS=111",
                "ADMIN_PASSWORD_HASH='$argon2id$v=19$m=65536,t=3,p=4$abc$def'",
                "SESSION_SECRET=0123456789abcdef0123456789abcdef",
                "ALLOWED_HOSTS=panel.contoh.id,localhost",
            ]
        ),
    )
    code = cli.main(["check-config", "--env-file", str(path)])
    out = capsys.readouterr().out
    assert "panic" not in out
    assert "argon2id" in out
    assert "cukup panjang" in out
    assert "panel.contoh.id" in out
    assert code == 0


def test_env_file_tidak_menimpa_variabel_lingkungan(tmp_path, monkeypatch, capsys) -> None:
    """Nilai dari shell/systemd harus menang atas isi berkas."""
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("UPCLOUD_API_TOKEN", "ucat_dari_lingkungan_123456")
    path = _env_file(tmp_path, "DRY_RUN=true\nUPCLOUD_API_TOKEN=ucat_dari_berkas_123456\n")
    assert cli.main(["check-config", "--env-file", str(path)]) == 1
    out = capsys.readouterr().out
    assert "DRY_RUN                false" in out  # nilai lingkungan menang


def test_check_config_tidak_mencemari_lingkungan(tmp_path, monkeypatch) -> None:
    """Regresi: konfigurasi tidak boleh bocor ke os.environ proses ini."""
    import os

    monkeypatch.delenv("UPCLOUD_MARKER_UJI", raising=False)
    path = _env_file(tmp_path, "UPCLOUD_MARKER_UJI=ada\n")
    cli.main(["check-config", "--env-file", str(path)])
    assert "UPCLOUD_MARKER_UJI" not in os.environ


def test_check_config_env_file_tidak_ada(tmp_path, capsys) -> None:
    code = cli.main(["check-config", "--env-file", str(tmp_path / "hilang.env")])
    assert code == 2
    assert "tidak ditemukan" in capsys.readouterr().err


def test_check_config_tanpa_env_file_tetap_jalan(capsys) -> None:
    # Tidak ada .env di direktori kerja CI; harus tetap memberi ringkasan.
    code = cli.main(["check-config"])
    out = capsys.readouterr().out
    assert "Ringkasan konfigurasi" in out
    assert code in (0, 1)


# ---------------------------------------------------------------------------
# account-add: jalur upgrade dari .env
# ---------------------------------------------------------------------------
def _akun_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'upgraded.db'}")
    monkeypatch.setenv("ACCOUNTS_ENCRYPTION_KEY", "kunci-upgrade-uji-0123456789abcdef")
    monkeypatch.setenv("MULTI_ACCOUNT_ENABLED", "true")
    from app.core.config import get_settings

    get_settings.cache_clear()


def test_account_add_from_env_memindahkan_token_env(tmp_path: Path, monkeypatch, capsys) -> None:
    _akun_env(tmp_path, monkeypatch)
    monkeypatch.setenv("UPCLOUD_API_TOKEN", "ucat_dari_env_1234567890")
    try:
        code = cli.main(
            [
                "account-add",
                "--slug",
                "produksi",
                "--label",
                "Produksi",
                "--default",
                "--from-env",
                "--max-servers",
                "3",
                "--min-credits",
                "5",
                "--max-monthly-cost",
                "40",
            ]
        )
    finally:
        from app.core.config import get_settings

        get_settings.cache_clear()

    out = capsys.readouterr().out
    assert code == 0
    assert "Akun 'produksi' ditambahkan" in out
    # Token tidak pernah dicetak utuh.
    assert "ucat_dari_env_1234567890" not in out
    assert "…7890" in out


def test_account_add_from_env_tanpa_token_ditolak(tmp_path: Path, monkeypatch, capsys) -> None:
    _akun_env(tmp_path, monkeypatch)
    monkeypatch.setenv("UPCLOUD_API_TOKEN", "")
    try:
        code = cli.main(["account-add", "--slug", "produksi", "--from-env"])
    finally:
        from app.core.config import get_settings

        get_settings.cache_clear()

    assert code == 2
    assert "UPCLOUD_API_TOKEN" in capsys.readouterr().err


def test_account_add_dari_stdin_tetap_berjalan(tmp_path: Path, monkeypatch) -> None:
    """Tanpa --from-env, token dibaca stdin seperti sebelumnya."""
    _akun_env(tmp_path, monkeypatch)
    _stdin("ucat_manual_1234567890\n")
    try:
        code = cli.main(["account-add", "--slug", "lab", "--label", "Lab"])
    finally:
        from app.core.config import get_settings

        get_settings.cache_clear()
    assert code == 0


def test_check_config_menandai_nilai_contoh_yang_belum_diisi(tmp_path) -> None:
    """Regresi: placeholder .env.example dulu dilaporkan 'terisi'."""
    env = tmp_path / ".env"
    env.write_text(
        "UPCLOUD_API_TOKEN=ganti-dengan-token-upcloud\n"
        "TELEGRAM_BOT_TOKEN=123456:ganti-dengan-token-bot\n"
        "SESSION_SECRET=" + "x" * 40 + "\n"
        "ADMIN_PASSWORD_HASH=$argon2id$v=19$m=65536,t=3,p=4$abc$def\n"
        "ALLOWED_TELEGRAM_IDS=111\n",
        encoding="utf-8",
    )
    assert cli.main(["check-config", "--env-file", str(env)]) == 1
