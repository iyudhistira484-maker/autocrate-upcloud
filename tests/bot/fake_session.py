"""Session Telegram palsu untuk test integrasi Dispatcher.

`RecordingSession` mengganti `aiogram.client.session.BaseSession` sehingga
`dispatcher.feed_update(...)` menjalankan jalur nyata (filter, middleware, FSM)
tanpa menyentuh api.telegram.org. Hasil setiap API call direkam untuk
diperiksa oleh test.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Callable

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, Message, User

DEFAULT_CHAT = 111
DEFAULT_USER = User(id=111, is_bot=False, first_name="Pengguna", full_name="Pengguna Uji", username="pengguna")


class RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.message_id = 100
        self.responses: list[Callable[[TelegramMethod[Any]], Any]] = []

    def method_names(self) -> list[str]:
        return [type(call).__name__ for call in self.calls]

    def texts(self) -> list[str]:
        """Teks semua pesan keluar, termasuk caption `SendPhoto`."""
        result: list[str] = []
        for call in self.calls:
            text = getattr(call, "text", None)
            if not isinstance(text, str):
                text = getattr(call, "caption", None)  # SendPhoto
            if isinstance(text, str):
                result.append(text)
        return result

    def photos(self) -> list[str]:
        """Nama berkas foto yang dikirim (banner bot)."""
        nama: list[str] = []
        for call in self.calls:
            if type(call).__name__ != "SendPhoto":
                continue
            foto = getattr(call, "photo", None)
            path = getattr(foto, "path", None)
            nama.append(str(path) if path is not None else "")
        return nama

    def markup_of_last(self) -> Any:
        for call in reversed(self.calls):
            markup = getattr(call, "reply_markup", None)
            if markup is not None:
                return markup
        return None

    async def close(self) -> None:  # pragma: no cover - tidak dipakai
        return None

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:  # pragma: no cover
        yield b""

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.calls.append(method)
        for override in self.responses:
            value = override(method)
            if value is not None:
                return value
        self.message_id += 1
        return self._default_result(bot, method)

    def _default_result(self, bot: Bot, method: TelegramMethod[Any]) -> Any:
        name = type(method).__name__
        if name == "SendPhoto":
            return Message(
                message_id=self.message_id,
                date=datetime.now(tz=timezone.utc),
                chat=Chat(id=DEFAULT_CHAT, type="private"),
                from_user=getattr(bot, "_me", DEFAULT_USER),
                caption=getattr(method, "caption", "") or "",
            ).as_(bot)
        if name in {"SendMessage", "EditMessageText", "SendDocument"}:
            return Message(
                message_id=self.message_id,
                date=datetime.now(tz=timezone.utc),
                chat=Chat(id=DEFAULT_CHAT, type="private"),
                from_user=getattr(bot, "_me", DEFAULT_USER),
                text=getattr(method, "text", "") or "",
            ).as_(bot)
        if name in {"AnswerCallbackQuery", "DeleteWebhook", "SetWebhook"}:
            return True
        if name == "GetMe":
            return DEFAULT_USER
        return True
