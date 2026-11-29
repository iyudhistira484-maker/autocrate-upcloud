"""Objek palsu pengganti aiogram untuk menguji handler tanpa jaringan.

aiogram 3.17 tidak menyertakan `aiogram.test_utils`, jadi dibuat minimal:
`FakeBot` hanya merekam `send_message`/`edit_message_text`, sementara
`FakeMessage` dan `FakeCallback` menyediakan atribut yang dipakai handler
(`answer`, `edit_text`, `from_user`, `chat`, `message`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class FakeUser:
    id: int = 111
    full_name: str = "Pengguna Uji"
    username: str = "pengguna"


@dataclass
class FakeChat:
    id: int = 111
    type: str = "private"


@dataclass
class SentMessage:
    chat_id: int
    text: str
    reply_markup: Any = None
    kind: str = "send"

    async def edit_text(self, text: str, reply_markup: Any = None, **kwargs: Any) -> "SentMessage":
        self.text = text
        self.reply_markup = reply_markup
        self.kind = "edit"
        return self


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[SentMessage] = []
        self.edited: list[SentMessage] = []
        self.answers: list[tuple[str | None, bool]] = []

    async def send_message(self, chat_id: int, text: str, reply_markup: Any = None, **kwargs: Any) -> SentMessage:
        message = SentMessage(chat_id=chat_id, text=text, reply_markup=reply_markup, kind="send")
        self.sent.append(message)
        return message

    async def edit_message_text(self, text: str, reply_markup: Any = None, **kwargs: Any) -> bool:
        self.edited.append(SentMessage(chat_id=0, text=text, reply_markup=reply_markup, kind="edit"))
        return True

    def last_text(self) -> str:
        if self.edited:
            return self.edited[-1].text
        if self.sent:
            return self.sent[-1].text
        return ""

    def all_text(self) -> str:
        return "\n".join([m.text for m in self.sent] + [m.text for m in self.edited])


class FakeMessage:
    def __init__(
        self,
        text: str = "",
        *,
        bot: FakeBot | None = None,
        user: FakeUser | None = None,
        chat: FakeChat | None = None,
    ) -> None:
        self.text = text
        self.bot = bot or FakeBot()
        self.from_user = user or FakeUser()
        self.chat = chat or FakeChat(id=self.from_user.id)
        self.message_id = 1
        self.date = datetime.now(tz=timezone.utc)
        self.sent: list[SentMessage] = []

    async def answer(self, text: str, reply_markup: Any = None, **kwargs: Any) -> "FakeMessage":
        self.sent.append(SentMessage(chat_id=self.chat.id, text=text, reply_markup=reply_markup))
        self.bot.sent.append(self.sent[-1])
        return self

    async def edit_text(self, text: str, reply_markup: Any = None, **kwargs: Any) -> "FakeMessage":
        record = SentMessage(chat_id=self.chat.id, text=text, reply_markup=reply_markup, kind="edit")
        self.sent.append(record)
        self.bot.edited.append(record)
        return self

    def last(self) -> str:
        return self.sent[-1].text if self.sent else ""


class FakeCallback:
    def __init__(
        self,
        data: str,
        *,
        bot: FakeBot | None = None,
        user: FakeUser | None = None,
        message: FakeMessage | None = None,
    ) -> None:
        self.data = data
        self.bot = bot or FakeBot()
        self.from_user = user or FakeUser()
        self.message = message or FakeMessage(bot=self.bot, user=self.from_user)
        self.answers: list[tuple[str | None, bool]] = []
        self.edited: list[SentMessage] = []

    async def answer(self, text: str | None = None, show_alert: bool = False, **kwargs: Any) -> bool:
        self.answers.append((text, show_alert))
        self.bot.answers.append((text, show_alert))
        return True


@dataclass
class HandlerContext:
    """Wadah hasil pemanggilan handler agar test bisa memeriksa efek samping."""

    bot: FakeBot = field(default_factory=FakeBot)
    messages: list[FakeMessage] = field(default_factory=list)
    callbacks: list[FakeCallback] = field(default_factory=list)

    def last_outgoing(self) -> str:
        texts: list[str] = [m.text for m in self.bot.sent] + [m.text for m in self.bot.edited]
        return texts[-1] if texts else ""
