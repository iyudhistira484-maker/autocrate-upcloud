"""Test konfigurasi: default aman, parsing, dan deteksi masalah startup."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings


def make(**overrides) -> Settings:
    base = {
        "_env_file": None,
        "session_secret": "s" * 40,
        "admin_password_hash": "$argon2id$v=19$m=65536,t=3,p=4$abc$def",
    }
    base.update(overrides)
    return Settings(**base)


def test_default_dry_run_true() -> None:
    settings = make()
    assert settings.dry_run is True
    assert settings.max_servers == 5
    assert settings.upcloud_cache_ttl_seconds == 3600


def test_token_disimpan_sebagai_secret() -> None:
    settings = make(upcloud_api_token="ucat_" + "a" * 30)
    assert settings.has_upcloud_token is True
    assert "ucat_" not in repr(settings)
    assert settings.upcloud_token == "ucat_" + "a" * 30


def test_tanpa_token_tidak_memaksa_dry_run_tapi_dilaporkan() -> None:
    settings = make(dry_run=False)
    problems = settings.startup_problems()
    assert any("UPCLOUD_API_TOKEN" in problem for problem in problems)


def test_session_secret_pendek_dilaporkan() -> None:
    problems = make(session_secret="pendek").startup_problems()
    assert any("SESSION_SECRET" in problem for problem in problems)


def test_webhook_tanpa_secret_dilaporkan() -> None:
    problems = make(telegram_use_webhook=True, telegram_bot_token="123456:abcdefghijklmnopqrstuvwxyz012345").startup_problems()
    assert any("TELEGRAM_WEBHOOK_SECRET" in problem for problem in problems)


def test_kunci_enkripsi_akun_divalidasi_saat_multi_akun() -> None:
    """Keputusan produk: kunci akun wajib, >= 32 karakter, dan beda dari sesi."""
    def problems(**overrides) -> list[str]:
        return make(multi_account_enabled=True, **overrides).startup_problems()

    assert not any("ENCRYPTION" in p for p in problems(accounts_encryption_key="k" * 40))
    assert any("ENCRYPTION" in p for p in problems(accounts_encryption_key=""))
    assert any("minimal 32" in p for p in problems(accounts_encryption_key="pendek"))
    # Sama dengan SESSION_SECRET: ditolak (mengganti kunci sesi tidak boleh
    # memaksa semua token akun diisi ulang).
    assert any("BERBEDA dari SESSION_SECRET" in p for p in problems(accounts_encryption_key="s" * 40))
    # Bila multi-akun mati, kunci tidak diminta.
    assert not any(
        "ENCRYPTION" in p
        for p in make(multi_account_enabled=False, accounts_encryption_key="").startup_problems()
    )


def test_allowed_ids_parsing() -> None:
    settings = make(allowed_telegram_ids=" 111, 222 ,333")
    assert settings.allowed_telegram_id_set == frozenset({111, 222, 333})
    assert make(allowed_telegram_ids="").allowed_telegram_id_set == frozenset()


def test_allowed_ids_bukan_angka_ditolak() -> None:
    with pytest.raises(ValueError):
        _ = make(allowed_telegram_ids="111,abc").allowed_telegram_id_set


def test_cookie_secure_auto_mengikuti_https() -> None:
    assert make(public_base_url="https://panel.example.com").cookie_secure is True
    assert make(public_base_url="http://localhost:8000").cookie_secure is False
    assert make(session_cookie_secure="true", public_base_url="http://localhost:8000").cookie_secure is True
    assert make(session_cookie_secure="false", public_base_url="https://x.example.com").cookie_secure is False


def test_default_ssh_keys_multibaris() -> None:
    settings = make(default_ssh_public_key="ssh-ed25519 AAAA uji@a\\n\\nssh-rsa BBBB uji@b")
    assert settings.default_ssh_keys == ("ssh-ed25519 AAAA uji@a", "ssh-rsa BBBB uji@b")


def test_secrets_for_redaction_hanya_nilai_panjang() -> None:
    settings = make(upcloud_api_token="ucat_" + "b" * 30, telegram_webhook_secret="")
    secrets = settings.secrets_for_redaction()
    assert any(value.startswith("ucat_") for value in secrets)
    assert all(len(value) >= 6 for value in secrets)


@pytest.mark.parametrize("value", ["ftp://x", "bukan-url", ""])
def test_base_url_tidak_valid(value: str) -> None:
    with pytest.raises(PydanticValidationError):
        make(public_base_url=value)


def test_log_level_divalidasi() -> None:
    assert make(log_level="debug").log_level == "DEBUG"
    with pytest.raises(PydanticValidationError):
        make(log_level="VERBOSE")


def test_webhook_path_dinormalisasi() -> None:
    assert make(telegram_webhook_path="tg/hook-abc").telegram_webhook_path == "/tg/hook-abc"
    with pytest.raises(PydanticValidationError):
        make(telegram_webhook_path="/tg/hook abc")
