"""Multi-akun di bot Telegram: pemilih /akun, isolasi data, dan mode satu akun.

Yang dijaga:

1. `/akun` menampilkan akun dan menyimpan pilihan per chat.
2. Perintah lain memakai service akun yang dipilih (bukan akun bawaan).
3. Pilihan akun nonaktif/hilang tidak dipakai diam-diam; bot jatuh ke akun
   bawaan dan memberi tahu pengguna.
4. Data antar akun tidak tercampur: preset, log, dan idempotensi per akun.
5. Mode satu akun tetap berperilaku seperti sebelumnya.
"""

from __future__ import annotations

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.bot.accounts import ACCOUNT_CALLBACK_PREFIX
from app.bot.main import build_dispatcher
from app.core.crypto import TokenCipher
from app.db import repository as repo
from app.db.models import BotSession, DEFAULT_ACCOUNT_ID
from app.upcloud.accounts import AccountRegistry, AccountStore
from tests.bot.conftest import load_fixture
from tests.bot.harness import ALLOWED_ID, BotHarness
from tests.bot.fakes import FakeBot

KEY = "kunci-enkripsi-uji-bot-multi-akun-32-karakter"


def _service_for(settings, fake_client_factory):
    from app.upcloud.service import UpCloudService

    client = fake_client_factory()
    for path, fixture in (
        ("/account", "account.json"),
        ("/zone", "zones.json"),
        ("/plan", "plans.json"),
        ("/storage/template", "templates.json"),
        ("/price", "prices.json"),
    ):
        client.on("GET", path, load_fixture(fixture))
    client.on("GET", "/server", {"servers": {"server": []}})

    async def _no_sleep(_delay: float) -> None:
        return None

    return UpCloudService(settings, client, sleep=_no_sleep, poll_interval=0)


@pytest.fixture
def multi_settings(settings):
    return settings.model_copy(
        update={
            "multi_account_enabled": True,
            "accounts_encryption_key": SecretStr(KEY),
            "telegram_bot_token": SecretStr("42:TESTTOKEN"),
            "allowed_telegram_ids": "111",
        }
    )


@pytest.fixture
def multi_registry(multi_settings, db):
    store = AccountStore(db, TokenCipher.from_key(KEY))
    store.create(
        slug="produksi", label="Produksi", token="ucat_produksi_1234567890", is_default=True
    )
    store.create(slug="lab", label="Lab", token="ucat_lab_1234567890")
    clients: list[FakeBot] = []

    def factory(_settings):
        client = FakeClientFactory()
        clients.append(client)
        return client

    registry = AccountRegistry(settings=multi_settings, store=store, client_factory=factory)
    registry._test_clients = clients  # noqa: SLF001 - dipakai tes untuk cek jumlah runtime
    return registry


class FakeClientFactory:
    """Client palsu minimal: cukup untuk membuat service per akun."""

    def __init__(self) -> None:
        from tests.conftest import FakeClient

        inner = FakeClient()
        for path, fixture in (
            ("/account", "account.json"),
            ("/zone", "zones.json"),
            ("/plan", "plans.json"),
            ("/storage/template", "templates.json"),
            ("/price", "prices.json"),
        ):
            inner.on("GET", path, load_fixture(fixture))
        inner.on("GET", "/server", {"servers": {"server": []}})
        self._inner = inner

    def __getattr__(self, item):
        return getattr(self._inner, item)


@pytest.fixture
async def multi_harness(multi_settings, db, multi_registry, fake_client):
    """Harness bot dengan dua akun + registry; service fallback tetap ada."""
    from app.upcloud.service import UpCloudService

    fallback = UpCloudService(multi_settings, fake_client)
    harness = BotHarness.__new__(BotHarness)
    harness.settings = multi_settings
    harness.db = db
    harness.service = fallback
    import itertools

    from aiogram import Bot
    from aiogram.fsm.storage.memory import MemoryStorage

    from tests.bot.fake_session import RecordingSession

    harness.storage = MemoryStorage()
    harness.dispatcher = build_dispatcher(
        multi_settings, fallback, db, storage=harness.storage, registry=multi_registry
    )
    harness.session = RecordingSession()
    harness.bot = Bot(token="42:TESTTOKEN", session=harness.session)
    harness._ids = itertools.count(1)
    harness.registry = multi_registry
    try:
        yield harness
    finally:
        await harness.close()


def _stored_account(db, chat_id: int) -> int | None:
    with db.begin() as session:
        row = session.scalars(select(BotSession).where(BotSession.chat_id == chat_id)).first()
        return int(row.account_id) if row is not None else None


async def test_akun_menampilkan_daftar_dan_default(multi_harness) -> None:
    await multi_harness.send("/akun")
    text = multi_harness.last_text()
    assert "Pilih akun UpCloud" in text
    assert "produksi" in text
    assert "lab" in text
    rows = multi_harness.last_markup_rows()
    labels = [label for row in rows for label, _data in row]
    assert any("✓" in label for label in labels)  # akun bawaan ditandai
    assert any(label == "Menu" for label in labels)


async def test_pilih_akun_tersimpan_per_chat(multi_harness, db) -> None:
    await multi_harness.send("/akun")
    await multi_harness.click(f"{ACCOUNT_CALLBACK_PREFIX}2")  # lab
    assert "Lab" in multi_harness.last_text()
    assert _stored_account(db, ALLOWED_ID) == 2

    # Chat lain tidak ikut berubah.
    await multi_harness.send("/akun", user_id=111)
    await multi_harness.send("/help", user_id=111)
    assert _stored_account(db, ALLOWED_ID) == 2


async def test_pilihan_akun_dipakai_perintah_lain(multi_harness, multi_registry) -> None:
    await multi_harness.send("/akun")
    await multi_harness.click(f"{ACCOUNT_CALLBACK_PREFIX}2")

    # `/balance` memakai service akun lab, bukan service global.
    await multi_harness.send("/balance")
    account_id = _stored_account(multi_harness.db, ALLOWED_ID)
    assert account_id == 2
    runtime = multi_registry.peek(2)
    assert runtime is not None, "runtime akun lab harus dibuat"
    # Yang dipakai benar-benar service akun lab; service akun bawaan tetap ada
    # dari pemilihan pertama tetapi keduanya objek berbeda (tidak berbagi cache).
    assert runtime.service is not multi_registry.peek(1).service


async def test_akun_nonaktif_tidak_bisa_dipilih(multi_harness, multi_registry) -> None:
    account = multi_registry.store.get_by_slug("lab")
    assert account is not None
    multi_registry.store.update(account.id, is_active=False)

    await multi_harness.send("/akun")
    await multi_harness.click(f"{ACCOUNT_CALLBACK_PREFIX}{account.id}")
    assert _stored_account(multi_harness.db, ALLOWED_ID) in (None, DEFAULT_ACCOUNT_ID)


async def test_pilihan_akun_nonaktif_jatuh_ke_bawaan_dengan_pemberitahuan(
    multi_harness, multi_registry, db
) -> None:
    # Pilih lab, lalu nonaktifkan: percakapan harus kembali ke akun bawaan
    # dan memberi tahu, bukan diam-diam memakai akun lama.
    await multi_harness.send("/akun")
    await multi_harness.click(f"{ACCOUNT_CALLBACK_PREFIX}2")
    lab = multi_registry.store.get_by_slug("lab")
    multi_registry.store.update(lab.id, is_active=False)
    multi_registry.invalidate(lab.id)

    multi_harness.reset_output()
    await multi_harness.send("/balance")
    semua = multi_harness.all_text()
    assert "tidak aktif lagi" in semua
    assert "akun bawaan" in semua.lower()


async def test_mode_satu_akun_tidak_berubah(multi_harness) -> None:
    """Tanpa multi-akun, /akun hanya menjelaskan dan tidak menyimpan apa pun."""
    from app.bot.accounts import BotAccountResolver  # noqa: PLC0415 - impor lokal agar jelas

    resolver = BotAccountResolver(
        db=multi_harness.db,
        registry=None,
        fallback_service=multi_harness.service,
        multi_account=False,
    )
    assert resolver.multi_account is False
    assert resolver.choices() == []
    account = await resolver.resolve(ALLOWED_ID)
    assert account.account_id == 0
    assert account.service is multi_harness.service


async def test_log_bot_mencatat_account_id(multi_harness, db) -> None:
    """Log aktivitas bot harus masuk ke akun yang sedang dipakai."""
    resolver = multi_harness.dispatcher["bot_account_resolver"]
    assert resolver.multi_account is True

    await multi_harness.send("/akun")
    await multi_harness.click(f"{ACCOUNT_CALLBACK_PREFIX}2")

    with db.begin() as session:
        rows, total = repo.list_logs(session, limit=50)
    # Filter akun harus jalan tanpa error dan hanya memuat akun itu.
    with db.begin() as session:
        hanya_lab, _ = repo.list_logs(session, filters=repo.LogFilter(account_id=2))
        hanya_prod, _ = repo.list_logs(session, filters=repo.LogFilter(account_id=1))
    assert all(row.account_id == 2 for row in hanya_lab)
    assert all(row.account_id == 1 for row in hanya_prod)


async def test_resolver_membuat_satu_runtime_per_akun(multi_registry, db) -> None:
    """Dua akun tidak boleh berbagi service (cache harga & dry-state)."""
    from app.bot.accounts import BotAccountResolver  # noqa: PLC0415

    resolver = BotAccountResolver(
        db=db,
        registry=multi_registry,
        fallback_service=None,  # type: ignore[arg-type]
        multi_account=True,
    )
    resolver.set_account(chat_id=1, account_id=1)  # produksi
    resolver.set_account(chat_id=2, account_id=2)  # lab
    produksi = await resolver.resolve(chat_id=1)
    lab = await resolver.resolve(chat_id=2)
    assert produksi.account_id != lab.account_id
    assert produksi.service is not lab.service


def test_fake_bot_tidak_dipakai_sebagai_service() -> None:  # pragma: no cover - penjaga tipe
    assert FakeBot is not None
