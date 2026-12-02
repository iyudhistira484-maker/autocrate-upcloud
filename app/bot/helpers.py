"""Helper bersama untuk handler bot."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.types import User

from app.bot import texts
from app.core.errors import AppError
from app.db import repository as repo
from app.db.session import Database
from app.upcloud.models import Plan, Template
from app.upcloud.service import Actor, UpCloudService

logger = logging.getLogger(__name__)

CREATE_LOCK_KEY = "create_lock"


@dataclass
class FlowContext:
    service: UpCloudService
    db: Database
    actor: Actor
    user: User
    state: FSMContext


async def safe_answer(callback: CallbackQuery, text: str | None = None, *, alert: bool = False) -> None:
    """`callback.answer` boleh gagal (query terlalu tua); jangan sampai memutus alur."""
    try:
        await callback.answer(text, show_alert=alert)
    except Exception:  # pragma: no cover - jaringan Telegram
        logger.debug("callback.answer gagal")


async def edit_or_send(callback: CallbackQuery, text: str, reply_markup: Any = None) -> None:
    """Edit pesan pada callback; bila sama/kedaluwarsa, kirim pesan baru."""
    message = callback.message
    if isinstance(message, Message):
        try:
            await message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=True)
            return
        except Exception:  # pesan tidak berubah atau terlalu tua
            try:
                await message.answer(text, reply_markup=reply_markup, disable_web_page_preview=True)
                return
            except Exception:  # pragma: no cover
                logger.debug("gagal mengirim pesan pengganti")
                return
    try:
        await callback.bot.send_message(callback.from_user.id, text, reply_markup=reply_markup)
    except Exception:  # pragma: no cover
        logger.debug("gagal mengirim pesan ke user")


async def reply_error(message: Message, error: AppError) -> None:
    await message.answer(texts.error_message(error.message, error.detail))


async def notify_error_callback(callback: CallbackQuery, error: AppError) -> None:
    await edit_or_send(callback, texts.error_message(error.message, error.detail))


def log_action(
    ctx_flow: FlowContext,
    *,
    action: str,
    status: str = "ok",
    target_id: str = "",
    target_label: str = "",
    message: str = "",
) -> None:
    """Tulis log aktivitas; kegagalan log tidak boleh menggagalkan aksi utama."""
    try:
        with ctx_flow.db.begin() as session:
            repo.add_log(
                session,
                actor_kind=ctx_flow.actor.kind,
                actor_id=ctx_flow.actor.id,
                action=action,
                status=status,
                target_type="server",
                target_id=target_id,
                target_label=target_label,
                message=message,
                dry_run=ctx_flow.service.is_dry_run(),
            )
    except Exception:  # pragma: no cover - DB tidak boleh mematikan alur
        logger.exception("gagal menulis log aktivitas")


def state_data(data: dict[str, Any]) -> dict[str, Any]:
    """Salinan aman: buang kunci rahasia bila ada."""
    return {k: v for k, v in data.items() if k not in {"password", "one_time_password", "token"}}


async def find_plan(service: UpCloudService, name: str) -> Plan | None:
    plans = await service.list_plans()
    return next((plan for plan in plans if plan.name == name), None)


async def find_template(service: UpCloudService, template_uuid: str) -> Template | None:
    templates = await service.list_templates()
    return next((t for t in templates if t.uuid == template_uuid), None)


def ssh_key_count(raw: str) -> int:
    return len([line for line in raw.splitlines() if line.strip()])


def account_id_of(bot_account) -> int | None:
    """`account_id` akun aktif percakapan, atau None untuk mode satu akun."""
    if bot_account is None:
        return None
    account_id = getattr(bot_account, "account_id", 0)
    return int(account_id) or None


def account_label_of(bot_account) -> str:
    """Label akun untuk pesan/log; kosong di mode satu akun."""
    if bot_account is None:
        return ""
    return str(getattr(bot_account, "label", "") or "")
