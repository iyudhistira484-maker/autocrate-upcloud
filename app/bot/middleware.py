"""Middleware bot: otorisasi pengguna, log aktivitas, dan injeksi service.

Urutan: AllowedUsers → ActivityLog → handler. Penolakan dilakukan di
AllowedUsers sehingga handler tidak pernah dijalankan untuk user tak dikenal.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

from app.db import repository as repo
from app.db.session import Database
from app.upcloud.service import Actor, UpCloudService

logger = logging.getLogger(__name__)

ALLOW_DENY_TEXT = "Akses ditolak. Akun Telegram ini tidak terdaftar sebagai pengguna panel."


def extract_user(event: TelegramObject) -> User | None:
    """Ambil pengirim dari Message/CallbackQuery.

    Dicek secara duck-typing (`from_user`) agar middleware juga bisa diuji
    dengan objek tiruan, bukan hanya tipe konkret aiogram.
    """
    user = getattr(event, "from_user", None)
    return user if user is not None else None


class DependenciesMiddleware(BaseMiddleware):
    """Menyuntikkan `service`, `db`, dan `actor` ke data handler."""

    def __init__(self, service: UpCloudService, db: Database) -> None:
        self.service = service
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = extract_user(event)
        actor = Actor(
            kind="telegram",
            id=str(user.id) if user else "unknown",
            label=(user.full_name if user else "Telegram"),
        )
        data["service"] = self.service
        data["db"] = self.db
        data["actor"] = actor
        return await handler(event, data)


class AllowedUsersMiddleware(BaseMiddleware):
    """Tolak semua user yang tidak ada di ALLOWED_TELEGRAM_IDS."""

    def __init__(self, allowed_ids: frozenset[int]) -> None:
        self.allowed_ids = allowed_ids

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = extract_user(event)
        if user is None or user.id not in self.allowed_ids:
            logger.warning("akses bot ditolak untuk user_id=%s", user.id if user else "unknown")
            await self._deny(event)
            return None
        data["telegram_user"] = user
        return await handler(event, data)

    async def _deny(self, event: TelegramObject) -> None:
        try:
            if hasattr(event, "data") and hasattr(event, "answer"):
                await event.answer(ALLOW_DENY_TEXT, show_alert=True)
            elif hasattr(event, "answer"):
                await event.answer(ALLOW_DENY_TEXT)
        except Exception:  # pragma: no cover - kegagalan jaringan Telegram
            logger.warning("gagal mengirim pesan penolakan")


class ActivityMiddleware(BaseMiddleware):
    """Catat aksi bot ke log aktivitas, tanpa data sensitif.

    Handler memberi tahu aksi lewat `data["log_action"]` (opsional). Bila tidak
    diisi, middleware hanya mencatat kegagalan in-bound yang tidak tertangani.
    """

    def __init__(self, db: Database, dry_run: bool) -> None:
        self.db = db
        self.dry_run = dry_run

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["log_action"] = None
        try:
            return await handler(event, data)
        except Exception as exc:  # handler seharusnya menangani error sendiri
            actor: Actor = data.get("actor") or Actor("telegram", "unknown", "Telegram")
            logger.exception("handler bot gagal: %s", type(exc).__name__)
            with self.db.begin() as session:
                repo.add_log(
                    session,
                    actor_kind=actor.kind,
                    actor_id=actor.id,
                    action="bot_error",
                    status="failed",
                    target_type="bot",
                    message=f"{type(exc).__name__}: {exc}"[:500],
                    dry_run=self.dry_run,
                )
            if hasattr(event, "data") and hasattr(event, "answer"):
                await event.answer("Terjadi kesalahan internal.", show_alert=True)
            elif hasattr(event, "answer"):
                await event.answer("Terjadi kesalahan internal. Perintah tidak diproses.")
            return None
