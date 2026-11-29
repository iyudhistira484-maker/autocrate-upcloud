"""Test otorisasi: hanya user di ALLOWED_TELEGRAM_IDS yang dilayani."""

from __future__ import annotations

from app.bot.middleware import AllowedUsersMiddleware, DependenciesMiddleware
from tests.bot.fakes import FakeCallback, FakeMessage, FakeUser


async def _run(middleware, event) -> dict:
    data: dict = {}
    called = {"handler": False}

    async def handler(_event, _data):
        called["handler"] = True
        return "ok"

    result = await middleware(handler, event, data)
    return {"result": result, "data": data, "called": called}


async def test_user_diizinkan_lolos(service, db) -> None:
    middleware = AllowedUsersMiddleware(frozenset({111}))
    outcome = await _run(middleware, FakeMessage(text="/start", user=FakeUser(id=111)))
    assert outcome["called"]["handler"] is True
    assert outcome["data"]["telegram_user"].id == 111


async def test_user_tidak_dikenal_ditolak_tanpa_handler() -> None:
    middleware = AllowedUsersMiddleware(frozenset({111}))
    message = FakeMessage(text="/create", user=FakeUser(id=999))
    outcome = await _run(middleware, message)

    assert outcome["called"]["handler"] is False
    assert "Akses ditolak" in message.last()


async def test_callback_asing_ditolak_dengan_alert() -> None:
    middleware = AllowedUsersMiddleware(frozenset({111}))
    callback = FakeCallback("act:create", user=FakeUser(id=999))
    outcome = await _run(middleware, callback)

    assert outcome["called"]["handler"] is False
    assert callback.answers and callback.answers[0][1] is True


async def test_allowlist_kosong_menolak_semua() -> None:
    middleware = AllowedUsersMiddleware(frozenset())
    message = FakeMessage(text="/start", user=FakeUser(id=111))
    outcome = await _run(middleware, message)
    assert outcome["called"]["handler"] is False


async def test_dependencies_middleware_menyuntik_service_dan_actor(service, db) -> None:
    middleware = DependenciesMiddleware(service, db)
    outcome = await _run(middleware, FakeMessage(text="/start", user=FakeUser(id=111, full_name="Budi")))
    data = outcome["data"]
    assert data["service"] is service
    assert data["db"] is db
    assert data["actor"].kind == "telegram"
    assert data["actor"].id == "111"
    assert data["actor"].label == "Budi"
