"""Akun UpCloud jamak: penyimpanan, enkripsi token, dan isolasi service.

Fokus pada hal yang paling berbahaya bila salah:
- token tidak boleh tersimpan/ditampilkan sebagai plaintext,
- cache & DryRunState **tidak boleh** dibagi antar akun,
- `DRY_RUN=true` global tidak bisa dilangkahi akun,
- akun terakhir tidak bisa dihapus.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.crypto import TokenCipher, TokenCipherError, mask_token, token_hint
from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.models import UpCloudAccount
from app.db.session import Database
from app.upcloud.accounts import (
    AccountError,
    AccountRegistry,
    AccountSettings,
    AccountStore,
    validate_slug,
)

KEY = "kunci-enkripsi-uji-yang-cukup-panjang-32"


@pytest.fixture
def store(tmp_path) -> AccountStore:
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'akun.db'}")
    init_db(engine)
    return AccountStore(Database(create_session_factory(engine)), TokenCipher.from_key(KEY))


# ---------------------------------------------------------------------------
# Enkripsi & penyamaran
# ---------------------------------------------------------------------------
def test_token_tidak_pernah_tersimpan_plaintext(store: AccountStore, tmp_path) -> None:
    token = "ucat_rahasia_sekali_1234567890"
    store.create(slug="produksi", label="Produksi", token=token)

    # Baca berkas SQLite mentah: token asli tidak boleh muncul.
    raw = (tmp_path / "akun.db").read_bytes()
    assert token.encode() not in raw
    # Tetapi bisa didekripsi kembali.
    assert store.token_for(1) == token


def test_token_hint_hanya_empat_karakter_akhir(store: AccountStore) -> None:
    account = store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    assert account.token_hint == "…1234"
    assert "ucat_" not in account.token_hint


def test_kunci_berbeda_tidak_bisa_mendekripsi(store: AccountStore) -> None:
    store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    lain = TokenCipher.from_key("kunci-lain-yang-juga-cukup-panjang-32-karakter")


    with store._db.begin() as session:
        encrypted = session.scalars(select(UpCloudAccount.token_encrypted)).one()
    with pytest.raises(TokenCipherError):
        lain.decrypt(encrypted)


def test_mask_token_tidak_membocorkan_isi() -> None:
    masked = mask_token("ucat_super_rahasia_9999")
    assert "ucat_super" not in masked
    assert "9999" in masked
    assert token_hint("abc") == "…"


def test_kunci_pendek_ditolak() -> None:
    with pytest.raises(TokenCipherError):
        TokenCipher.from_key("pendek")


# ---------------------------------------------------------------------------
# Validasi slug
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("slug", ["produksi", "lab", "klien-a", "akun2"])
def test_slug_valid(slug: str) -> None:
    assert validate_slug(slug) == slug


def test_slug_huruf_besar_dinormalkan() -> None:
    # "Produksi" diterima tapi disimpan sebagai "produksi" agar URL konsisten.
    assert validate_slug("  Produksi ") == "produksi"


@pytest.mark.parametrize("slug", ["", "-awal", "akhir-", "a b", "settings", "login"])
def test_slug_ditolak(slug: str) -> None:
    with pytest.raises(AccountError):
        validate_slug(slug)


def test_slug_ganda_ditolak(store: AccountStore) -> None:
    store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    with pytest.raises(AccountError):
        store.create(slug="lab", label="Lain", token="ucat_zzzzzzzz9999")


# ---------------------------------------------------------------------------
# CRUD & aturan akun
# ---------------------------------------------------------------------------
def test_akun_terakhir_tidak_bisa_dihapus(store: AccountStore) -> None:
    store.create(slug="satu", label="Satu", token="ucat_abcdefgh1234")
    with pytest.raises(AccountError):
        store.delete(1)


def test_hapus_akun_kedua_boleh(store: AccountStore) -> None:
    store.create(slug="satu", label="Satu", token="ucat_abcdefgh1234")
    store.create(slug="dua", label="Dua", token="ucat_zzzzzzzz9999")
    store.delete(2)
    assert [account.slug for account in store.list_snapshots()] == ["satu"]


def test_hanya_satu_akun_default(store: AccountStore) -> None:
    store.create(slug="satu", label="Satu", token="ucat_abcdefgh1234", is_default=True)
    store.create(slug="dua", label="Dua", token="ucat_zzzzzzzz9999", is_default=True)
    defaults = [account.slug for account in store.list_snapshots() if account.is_default]
    assert defaults == ["dua"]


def test_update_token_menghapus_metadata_verifikasi(store: AccountStore) -> None:
    store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    store.record_check(1, ok=True, message="Token valid.", username="contoh-user")
    assert store.get(1).username == "contoh-user"

    store.update(1, token="ucat_token_baru_5678")
    setelah = store.get(1)
    assert setelah.username == ""  # hasil verifikasi lama tidak berlaku
    assert setelah.token_hint == "…5678"
    assert store.token_for(1) == "ucat_token_baru_5678"


def test_snapshot_tidak_memuat_token(store: AccountStore) -> None:
    account = store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    assert not hasattr(account, "token")
    assert "ucat_abcdefgh1234" not in repr(account)
    assert "token_encrypted" not in repr(account)


# ---------------------------------------------------------------------------
# Penggabungan batas per akun
# ---------------------------------------------------------------------------
def _settings(**overrides) -> Settings:
    base = {
        "session_secret": type(Settings().session_secret)("x" * 40),
        "admin_password_hash": type(Settings().admin_password_hash)("$argon2id$v=19$x$y"),
        "upcloud_api_token": type(Settings().upcloud_api_token)(""),
        "dry_run": True,
        "max_servers": 5,
        "min_credits_required": 5.0,
        "max_monthly_cost": 0.0,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_batas_akun_menimpa_global(store: AccountStore) -> None:
    account = store.create(
        slug="lab", label="Lab", token="ucat_abcdefgh1234", max_servers=2, dry_run=False
    )
    effective = AccountSettings.resolve(account, _settings(max_servers=9, dry_run=False))
    assert effective.max_servers == 2
    assert effective.dry_run is False


def test_dry_run_global_selalu_menang(store: AccountStore) -> None:
    """Akun tidak boleh memaksa aksi nyata bila pengaman global menyala."""
    account = store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234", dry_run=False)
    effective = AccountSettings.resolve(account, _settings(dry_run=True))
    assert effective.dry_run is True


def test_batas_kosong_memakai_nilai_global(store: AccountStore) -> None:
    account = store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    effective = AccountSettings.resolve(account, _settings(max_servers=7))
    assert effective.max_servers == 7


# ---------------------------------------------------------------------------
# Registry: isolasi service antar akun
# ---------------------------------------------------------------------------
def test_registry_memberi_service_terpisah_per_akun(store: AccountStore) -> None:
    """Cache harga/plan hidup di dalam service: tidak boleh dibagi."""
    store.create(slug="satu", label="Satu", token="ucat_aaaaaaaa1111", dry_run=True)
    store.create(slug="dua", label="Dua", token="ucat_bbbbbbbb2222", dry_run=True)
    settings = _settings()
    registry = AccountRegistry(settings=settings, store=store)

    async def jalankan():
        a = await registry.for_slug("satu")
        b = await registry.for_slug("dua")
        assert a is not None and b is not None
        assert a.service is not b.service
        assert a.service.cache is not b.service.cache
        assert a.service.dry_state is not b.service.dry_state
        # Dipanggil dua kali: runtime yang sama dipakai ulang (tidak membocorkan koneksi).
        lagi = await registry.for_slug("satu")
        assert lagi is a
        await registry.aclose()

    asyncio.run(jalankan())


def test_registry_memakai_token_akun_bukan_token_env(store: AccountStore) -> None:
    store.create(slug="lab", label="Lab", token="ucat_token_akun_999999", dry_run=True)
    settings = _settings(upcloud_api_token=type(Settings().upcloud_api_token)("ucat_dari_env_000000"))
    registry = AccountRegistry(settings=settings, store=store)

    async def jalankan():
        runtime = await registry.for_slug("lab")
        assert runtime is not None
        # Service milik akun memakai token akun, bukan token .env.
        assert runtime.service.settings.upcloud_token == "ucat_token_akun_999999"
        await registry.aclose()

    asyncio.run(jalankan())


def test_registry_akun_nonaktif_ditolak(store: AccountStore) -> None:
    store.create(slug="lab", label="Lab", token="ucat_abcdefgh1234")
    store.update(1, is_active=False)
    registry = AccountRegistry(settings=_settings(), store=store)

    async def jalankan():
        assert await registry.for_slug("lab") is None
        await registry.aclose()

    asyncio.run(jalankan())


def test_registry_menyensor_semua_token_akun(store: AccountStore) -> None:
    store.create(slug="satu", label="Satu", token="ucat_aaaaaaaa1111")
    store.create(slug="dua", label="Dua", token="ucat_bbbbbbbb2222")
    registry = AccountRegistry(settings=_settings(), store=store)
    secrets = registry.secrets_for_redaction()
    assert "ucat_aaaaaaaa1111" in secrets
    assert "ucat_bbbbbbbb2222" in secrets


def test_account_id_terpisah_per_tabel(store: AccountStore) -> None:
    """Kolom account_id ada di tabel lama (migrasi) dan default 1."""
    engine = store._db.session().get_bind()
    with engine.connect() as conn:
        for table in ("activity_logs", "created_servers", "presets", "bot_sessions"):
            columns = {
                row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            }
            assert "account_id" in columns, f"{table} belum punya account_id"
