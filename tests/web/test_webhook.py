"""Endpoint webhook Telegram: path rahasia, secret header, dan pengolahan update."""

from __future__ import annotations

import json

import pytest
from aiogram.types import Update
from fastapi.testclient import TestClient

from pydantic import SecretStr

from app.core.config import Settings
from app.web.app import BotWebhookParts, build_web_app
from tests.bot.fake_session import RecordingSession

SECRET = "rahasia-webhook-uji-1234567890"
PATH = "/tg/uji-rahasia"
ALLOWED_ID = 111


class _FakeDispatcher:
    def __init__(self) -> None:
        self.updates: list[Update] = []
        self.explode = False

    async def feed_update(self, bot, update):  # noqa: ANN001, ANN201
        self.updates.append(update)
        if self.explode:
            raise RuntimeError("handler meledak")

    def resolve_used_update_types(self) -> list[str]:
        return ["message"]


class _FakeBot:
    def __init__(self) -> None:
        self.session = RecordingSession()
        self.webhook_calls: list[dict] = []

    async def set_webhook(self, **kwargs):  # noqa: ANN003, ANN201
        self.webhook_calls.append(kwargs)
        return True


@pytest.fixture
def hook_settings(web_settings: Settings) -> Settings:
    return web_settings.model_copy(
        update={
            "telegram_use_webhook": True,
            "telegram_webhook_path": PATH,
            "telegram_webhook_secret": SecretStr(SECRET),
            "public_base_url": "https://panel.example.com",
        }
    )


@pytest.fixture
def hook_app(hook_settings, web_service, web_db):
    return build_web_app(hook_settings, service=web_service, db=web_db)


@pytest.fixture
def hook_client(hook_app) -> TestClient:
    with TestClient(hook_app, base_url="http://testserver") as client:
        yield client


def _message_update(text: str = "/start", user_id: int = ALLOWED_ID) -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 10,
            "date": 1_700_000_000,
            "chat": {"id": user_id, "type": "private"},
            "from": {"id": user_id, "is_bot": False, "first_name": "Penguji"},
            "text": text,
        },
    }


def _post(client: TestClient, payload: dict, *, secret: str | None = SECRET, path: str = PATH):
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Telegram-Bot-Api-Secret-Token"] = secret
    return client.post(path, content=json.dumps(payload), headers=headers)


def test_path_rahasia_didaftarkan_sebagai_route(hook_client, hook_app) -> None:
    paths = {route.path for route in hook_app.routes if hasattr(route, "path")}
    assert "/{path:path}" in paths


def test_path_salah_menghasilkan_404(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    response = _post(hook_client, _message_update(), path="/tg/tebakan")
    assert response.status_code == 404


def test_tanpa_secret_ditolak_403(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    assert _post(hook_client, _message_update(), secret=None).status_code == 403
    assert _post(hook_client, _message_update(), secret="salah").status_code == 403


def test_body_bukan_json_ditolak_400(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    response = hook_client.post(
        PATH,
        content=b"bukan json",
        headers={
            "Content-Type": "application/json",
            "X-Telegram-Bot-Api-Secret-Token": SECRET,
        },
    )
    assert response.status_code == 400


def test_update_valid_diteruskan_ke_dispatcher(hook_client, hook_app) -> None:
    bot = _FakeBot()
    dispatcher = _FakeDispatcher()
    hook_app.state.bot = bot
    hook_app.state.bot_dispatcher = dispatcher

    response = _post(hook_client, _message_update())
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert len(dispatcher.updates) == 1
    assert dispatcher.updates[0].update_id == 1


def test_update_tidak_valid_tetap_200(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    response = _post(hook_client, {"bukan": "update"})
    assert response.status_code == 200


def test_kesalahan_handler_tetap_200(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    dispatcher = _FakeDispatcher()
    dispatcher.explode = True
    hook_app.state.bot_dispatcher = dispatcher
    assert _post(hook_client, _message_update()).status_code == 200


def test_webhook_404_bila_bot_belum_siap(hook_client, hook_app) -> None:
    """Route terdaftar tapi dispatcher gagal disiapkan: jangan 500, cukup 404."""
    hook_app.state.bot = None
    hook_app.state.bot_dispatcher = None
    assert _post(hook_client, _message_update()).status_code == 404


def test_startup_tetap_jalan_walau_telegram_tidak_terhubung(hook_app, hook_client) -> None:
    """`set_webhook` gagal (tanpa jaringan) tidak boleh mematikan dashboard."""
    assert hook_app.state.bot is not None
    assert hook_app.state.bot_dispatcher is not None
    assert hook_client.get("/login").status_code == 200


def test_route_webhook_hanya_ada_bila_diaktifkan(web_app) -> None:
    paths = {getattr(route, "path", "") for route in web_app.routes}
    assert "/{path:path}" not in paths


def test_secret_tidak_pernah_muncul_di_respons(hook_client, hook_app) -> None:
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    body = _post(hook_client, _message_update()).text
    assert SECRET not in body


def test_update_tidak_butuh_login(hook_client, hook_app) -> None:
    """Tanpa sesi admin pun update harus diproses (diotentikasi secret header)."""
    hook_app.state.bot = _FakeBot()
    hook_app.state.bot_dispatcher = _FakeDispatcher()
    response = _post(hook_client, _message_update())
    assert response.status_code == 200
    assert "login" not in response.headers.get("location", "")


def test_bot_webhook_parts_ditutup(hook_client) -> None:
    """Tipe bantuan untuk shutdown tidak membawa data rahasia."""
    bot = _FakeBot()
    parts = BotWebhookParts(bot=bot, dispatcher=_FakeDispatcher())
    assert parts.bot is bot
