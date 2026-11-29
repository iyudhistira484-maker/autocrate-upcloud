"""/balance: saldo kredit dan batas resource akun."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.helpers import edit_or_send, safe_answer
from app.core.errors import AppError
from app.upcloud.service import UpCloudService

router = Router(name="balance")


async def _balance_text(service: UpCloudService) -> str:
    account = await service.get_account()
    active = await service.count_active_servers()
    return texts.balance(
        account,
        max_servers=service.settings.max_servers,
        active=active,
        currency=service.settings.display_currency,
        min_credits=service.settings.min_credits_required,
    )


@router.message(Command("balance"))
async def cmd_balance(message: Message, service: UpCloudService) -> None:
    try:
        text = await _balance_text(service)
    except AppError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    await message.answer(
        text,
        reply_markup=keyboards.main_menu(dry_run=service.is_dry_run()),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "act:balance")
async def cb_balance(callback: CallbackQuery, service: UpCloudService) -> None:
    try:
        text = await _balance_text(service)
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await safe_answer(callback)
    await edit_or_send(callback, text, keyboards.main_menu(dry_run=service.is_dry_run()))
