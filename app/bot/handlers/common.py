"""/start, /help, menu utama, navigasi Kembali/Batal, dan penanganan error."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.helpers import edit_or_send, safe_answer
from app.core.errors import AppError
from app.upcloud.service import UpCloudService

logger = logging.getLogger(__name__)
router = Router(name="common")


async def show_home(
    *,
    edit: CallbackQuery | None = None,
    message: Message | None = None,
    service: UpCloudService,
    multi_account: bool = False,
) -> None:
    text = texts.WELCOME
    notice = texts.dry_run_notice(service.is_dry_run())
    if notice:
        text = f"{text}\n\n{notice}"
    markup = keyboards.main_menu(dry_run=service.is_dry_run(), multi_account=multi_account)
    if edit is not None:
        await edit_or_send(edit, text, markup)
    elif message is not None:
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    service: UpCloudService,
    bot_account=None,
) -> None:
    await state.clear()
    await show_home(
        message=message, service=service, multi_account=getattr(bot_account, "account_id", 0) > 0
    )


@router.message(Command("help"))
async def cmd_help(message: Message, service: UpCloudService) -> None:
    await message.answer(texts.HELP, disable_web_page_preview=True)


@router.callback_query(F.data == "act:home")
async def cb_home(
    callback: CallbackQuery,
    state: FSMContext,
    service: UpCloudService,
    bot_account=None,
) -> None:
    await state.clear()
    await safe_answer(callback)
    await show_home(
        edit=callback, service=service, multi_account=getattr(bot_account, "account_id", 0) > 0
    )


@router.callback_query(F.data == "act:cancel")
async def cb_cancel(
    callback: CallbackQuery,
    state: FSMContext,
    service: UpCloudService,
    bot_account=None,
) -> None:
    await state.clear()
    await safe_answer(callback, "Dibatalkan")
    await edit_or_send(
        callback,
        texts.CANCELLED,
        keyboards.main_menu(
            dry_run=service.is_dry_run(), multi_account=getattr(bot_account, "account_id", 0) > 0
        ),
    )


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message, state: FSMContext, service: UpCloudService, bot_account=None
) -> None:
    await state.clear()
    await message.answer(
        texts.CANCELLED,
        reply_markup=keyboards.main_menu(
            dry_run=service.is_dry_run(), multi_account=getattr(bot_account, "account_id", 0) > 0
        ),
    )


@router.callback_query(F.data.startswith("act:back:"))
async def cb_back_placeholder(callback: CallbackQuery) -> None:
    """Navigasi Kembali ditangani handler alur; ini mencegah callback menggantung."""
    await safe_answer(callback, "Gunakan tombol pada pesan terakhir.")


async def notify_error(target: Message | CallbackQuery, error: AppError) -> None:
    text = texts.error_message(error.message, error.detail)
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text)
    else:
        await target.answer(text, disable_web_page_preview=True)


__all__ = ["router", "show_home", "notify_error"]
