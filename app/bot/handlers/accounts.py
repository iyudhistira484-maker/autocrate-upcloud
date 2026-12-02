"""/akun: pilih akun UpCloud untuk percakapan bot ini.

Satu bot melayani banyak akun. Pilihan disimpan per chat di `bot_sessions`
(`account_id`), sehingga `/akun` sekali lalu semua perintah memakai akun itu.
Di mode satu akun, perintah ini hanya menjelaskan cara mengaktifkan multi-akun.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.accounts import ACCOUNT_CALLBACK_PREFIX, ACCOUNT_LIST_CALLBACK, BotAccountResolver
from app.bot.helpers import edit_or_send, safe_answer

logger = logging.getLogger(__name__)
router = Router(name="accounts")


def _chat_id(event: Message | CallbackQuery) -> int | None:
    chat = getattr(event, "chat", None)
    if chat is not None:
        return int(chat.id)
    user = getattr(event, "from_user", None)
    return int(user.id) if user is not None else None


async def _send_picker(
    target: Message | CallbackQuery, resolver: BotAccountResolver, *, edit: bool
) -> None:
    if not resolver.multi_account:
        text = texts.account_single_mode()
        if edit and isinstance(target, CallbackQuery):
            await edit_or_send(target, text, keyboards.main_menu(dry_run=False))
        else:
            await target.answer(text)  # type: ignore[union-attr]
        return

    chat_id = _chat_id(target) or 0
    current = resolver.describe_current(chat_id)
    choices = resolver.choices()
    text = texts.account_picker(choices, current.id if current else None)
    markup = keyboards.account_picker(choices, current.id if current else None)
    if edit and isinstance(target, CallbackQuery):
        await edit_or_send(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup, disable_web_page_preview=True)  # type: ignore[union-attr]


@router.message(Command("akun", "accounts"))
async def cmd_accounts(message: Message, bot_account_resolver: BotAccountResolver) -> None:
    await _send_picker(message, bot_account_resolver, edit=False)


@router.callback_query(F.data == ACCOUNT_LIST_CALLBACK)
async def cb_accounts(callback: CallbackQuery, bot_account_resolver: BotAccountResolver) -> None:
    await safe_answer(callback)
    await _send_picker(callback, bot_account_resolver, edit=True)


@router.callback_query(F.data.startswith(ACCOUNT_CALLBACK_PREFIX))
async def cb_pick_account(callback: CallbackQuery, bot_account_resolver: BotAccountResolver) -> None:
    raw = (callback.data or "")[len(ACCOUNT_CALLBACK_PREFIX) :]
    if not raw.isdigit():
        await safe_answer(callback, "Pilihan akun tidak dikenali.", alert=True)
        return

    wanted = int(raw)
    choices = {item.id: item for item in bot_account_resolver.choices(only_active=True)}
    if wanted not in choices:
        # Akun nonaktif/hilang: jangan diam-diam pindah akun.
        await safe_answer(callback, "Akun itu tidak aktif. Pilih akun lain.", alert=True)
        return

    chat_id = _chat_id(callback)
    if chat_id is None:
        await safe_answer(callback, "Chat tidak dikenali.", alert=True)
        return

    bot_account_resolver.set_account(chat_id, wanted)
    choice = choices[wanted]
    await safe_answer(callback, f"Akun: {choice.label}")
    await edit_or_send(
        callback,
        texts.account_switched(choice),
        keyboards.main_menu(dry_run=False, multi_account=True),
    )
