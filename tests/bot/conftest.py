"""Fixture khusus test bot: FSM nyata, DB in-memory, service dengan FakeClient."""

from __future__ import annotations

from typing import Any

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.session import Database
from app.upcloud.service import Actor, UpCloudService
from tests.bot.fakes import FakeBot, FakeCallback, FakeMessage, FakeUser
from tests.conftest import load_fixture


@pytest.fixture
def fsm_storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def fsm_context(fsm_storage: MemoryStorage) -> FSMContext:
    key = StorageKey(bot_id=1, chat_id=111, user_id=111)
    return FSMContext(storage=fsm_storage, key=key)


@pytest.fixture
def db() -> Database:
    engine = create_db_engine("sqlite+pysqlite://")
    init_db(engine)
    return Database(create_session_factory(engine))


@pytest.fixture
def actor() -> Actor:
    return Actor(kind="telegram", id="111", label="Pengguna Uji")


@pytest.fixture
def bot_service(settings, fake_client):
    """Service dry-run dengan data referensi API yang sudah disiapkan."""
    fake_client.on("GET", "/account", load_fixture("account.json"))
    fake_client.on("GET", "/zone", load_fixture("zones.json"))
    fake_client.on("GET", "/plan", load_fixture("plans.json"))
    fake_client.on("GET", "/storage/template", load_fixture("templates.json"))
    fake_client.on("GET", "/price", load_fixture("prices.json"))
    # FakeClient membaca `responses` untuk iter_all_pages; /server kosong agar
    # precheck tidak menemukan hostname ganda.
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    return UpCloudService(settings, fake_client, sleep=_no_sleep, poll_interval=0)


async def _no_sleep(_delay: float) -> None:
    return None


@pytest.fixture
def bot() -> FakeBot:
    return FakeBot()


@pytest.fixture
def user() -> FakeUser:
    return FakeUser(id=111, full_name="Pengguna Uji")


@pytest.fixture
def message(bot: FakeBot, user: FakeUser) -> FakeMessage:
    return FakeMessage(bot=bot, user=user)


@pytest.fixture
def make_callback(bot: FakeBot, user: FakeUser, message: FakeMessage):
    def _make(data: str) -> FakeCallback:
        return FakeCallback(data, bot=bot, user=user, message=message)

    return _make


def payload(data: dict[str, Any]) -> dict[str, Any]:
    return data


@pytest.fixture
async def harness(settings, bot_service, db):
    """Dispatcher + bot palsu untuk menguji alur end-to-end."""
    from tests.bot.harness import BotHarness

    configured = settings.model_copy(
        update={
            "telegram_bot_token": type(settings.telegram_bot_token)("42:TESTTOKEN"),
            "allowed_telegram_ids": "111",
        }
    )
    instance = BotHarness(configured, bot_service, db)
    try:
        yield instance
    finally:
        await instance.close()
