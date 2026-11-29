"""Harness test bot: jalankan update nyata lewat Dispatcher dengan session palsu."""

from __future__ import annotations

import itertools
from datetime import datetime, timezone
from typing import Any

from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, Update, User as TelegramUser

from app.bot.main import build_dispatcher
from app.core.config import Settings
from app.db.session import Database
from app.upcloud.service import UpCloudService
from tests.bot.fake_session import RecordingSession

ALLOWED_ID = 111
OUTSIDER_ID = 999


class BotHarness:
    """Membungkus Dispatcher + Bot palsu; API Telegram direkam di `session`."""

    def __init__(self, settings: Settings, service: UpCloudService, db: Database) -> None:
        self.settings = settings
        self.service = service
        self.db = db
        self.storage = MemoryStorage()
        self.dispatcher = build_dispatcher(settings, service, db, storage=self.storage)
        self.session = RecordingSession()
        self.bot = Bot(token="42:TESTTOKEN", session=self.session)
        self._ids = itertools.count(1)

    async def close(self) -> None:
        await self.bot.session.close()

    # ------------------------------------------------------------------ input
    async def send(self, text: str, *, user_id: int = ALLOWED_ID, first_name: str = "Pengguna") -> None:
        update = Update(
            update_id=next(self._ids),
            message=Message(
                message_id=next(self._ids),
                date=datetime.now(tz=timezone.utc),
                chat=Chat(id=user_id, type="private"),
                from_user=TelegramUser(id=user_id, is_bot=False, first_name=first_name, full_name=first_name),
                text=text,
            ),
        )
        await self.dispatcher.feed_update(self.bot, update)

    async def click(self, data: str, *, user_id: int = ALLOWED_ID) -> None:
        update = Update(
            update_id=next(self._ids),
            callback_query=CallbackQuery(
                id=str(next(self._ids)),
                from_user=TelegramUser(id=user_id, is_bot=False, first_name="Pengguna"),
                chat_instance="test",
                data=data,
                message=Message(
                    message_id=next(self._ids),
                    date=datetime.now(tz=timezone.utc),
                    chat=Chat(id=user_id, type="private"),
                    text="pesan sebelumnya",
                ),
            ),
        )
        await self.dispatcher.feed_update(self.bot, update)

    # ----------------------------------------------------------------- output
    def texts(self) -> list[str]:
        """Semua teks yang dikirim bot (termasuk yang lewat `message.answer`).

        Method `edit_text`/`answer` dari aiogram memakai `Bot.__call__` yang
        memanggil `session.make_request`; RecordingSession mencatatnya. Pesan
        hasil `callback.answer` (alert) tidak berupa teks pesan, jadi tidak
        masuk daftar ini.
        """
        return self.session.texts()

    def last_text(self) -> str:
        texts = self.texts()
        return texts[-1] if texts else ""

    def all_text(self) -> str:
        return "\n".join(self.texts())

    def callback_data(self) -> list[str]:
        values: list[str] = []
        for call in self.session.calls:
            markup: Any = getattr(call, "reply_markup", None)
            if markup is None:
                continue
            for row in getattr(markup, "inline_keyboard", []):
                for button in row:
                    if button.callback_data:
                        values.append(button.callback_data)
        return values

    def last_markup_rows(self) -> list[list[tuple[str, str]]]:
        for call in reversed(self.session.calls):
            markup: Any = getattr(call, "reply_markup", None)
            if markup is None:
                continue
            return [
                [(button.text, button.callback_data or "") for button in row]
                for row in getattr(markup, "inline_keyboard", [])
            ]
        return []

    def reset_output(self) -> None:
        self.session.calls.clear()

    def use_settings(self, settings: Settings) -> None:
        """Ganti konfigurasi service (mis. menyetel DEFAULT_SSH_PUBLIC_KEY)."""
        self.service.settings = settings
