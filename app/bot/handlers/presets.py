"""/presets: buat VPS cepat dari preset. Konfirmasi tetap diminta."""

from __future__ import annotations

import asyncio
import logging
import uuid as uuidlib

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.handlers.create import send_summary
from app.bot.helpers import account_id_of, edit_or_send, safe_answer
from app.bot.states import CreateFlow, PresetFlow
from app.core.errors import ValidationError
from app.core.validation import validate_hostname, validate_ssh_public_keys
from app.db import repository as repo
from app.db.models import Preset
from app.db.session import Database
from app.upcloud.service import UpCloudService

logger = logging.getLogger(__name__)
router = Router(name="presets")


def _load_presets(db: Database, account_id: int | None = None) -> list[Preset]:
    with db.begin() as session:
        return repo.list_presets(session, **({"account_id": account_id} if account_id else {}))


def _load_preset(db: Database, preset_id: int, account_id: int | None = None) -> Preset | None:
    with db.begin() as session:
        return repo.get_preset(session, preset_id, **({"account_id": account_id} if account_id else {}))


async def _send_list(
    target: Message | CallbackQuery,
    db: Database,
    service: UpCloudService,
    account_id: int | None = None,
) -> None:
    presets = await asyncio.to_thread(_load_presets, db, account_id)
    items = [(preset.id, preset.name) for preset in presets]
    text = texts.presets_list(
        [
            (preset.id, preset.name, preset.zone, preset.plan, preset.template_title, preset.storage_size_gb)
            for preset in presets
        ]
    )
    multi = account_id is not None
    markup = (
        keyboards.presets(items)
        if items
        else keyboards.main_menu(dry_run=service.is_dry_run(), multi_account=multi)
    )
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.message(Command("presets"))
async def cmd_presets(message: Message, db: Database, service: UpCloudService, bot_account=None) -> None:
    await _send_list(message, db, service, account_id_of(bot_account))


@router.callback_query(F.data == "act:presets")
async def cb_presets(
    callback: CallbackQuery, db: Database, service: UpCloudService, bot_account=None
) -> None:
    await safe_answer(callback)
    await _send_list(callback, db, service, account_id_of(bot_account))


@router.callback_query(PresetFlow.pick, F.data == "act:home")
async def cb_preset_home(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    await state.clear()
    await safe_answer(callback)
    await edit_or_send(callback, texts.BACK_TO_MENU, keyboards.main_menu(dry_run=service.is_dry_run()))


@router.callback_query(F.data.startswith("act:preset:"))
async def cb_preset_pick(
    callback: CallbackQuery, state: FSMContext, db: Database, service: UpCloudService, bot_account=None
) -> None:
    preset_id = int(callback.data.rsplit(":", 1)[1])
    preset = await asyncio.to_thread(_load_preset, db, preset_id, account_id_of(bot_account))
    if preset is None:
        await safe_answer(callback, "Preset tidak ditemukan", alert=True)
        await _send_list(callback, db, service)
        return

    await state.set_state(PresetFlow.hostname)
    await state.update_data(preset_id=preset.id, idempotency_key=uuidlib.uuid4().hex)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        "\n".join(
            [
                f"<b>Preset: {preset.name}</b>",
                f"Zone    : <code>{preset.zone}</code>",
                f"Plan    : <code>{preset.plan}</code>",
                f"OS      : {preset.template_title}",
                f"Storage : <code>{preset.storage_size_gb} GB</code>",
                "",
                texts.hostname_prompt(),
            ]
        ),
        keyboards.back_cancel(back="presets"),
    )


@router.callback_query(PresetFlow.hostname, F.data == "act:back:presets")
async def cb_preset_back(callback: CallbackQuery, state: FSMContext, db: Database, service: UpCloudService) -> None:
    await state.set_state(PresetFlow.pick)
    await safe_answer(callback)
    await _send_list(callback, db, service)


@router.message(PresetFlow.hostname)
async def msg_preset_hostname(
    message: Message, state: FSMContext, db: Database, service: UpCloudService, bot_account=None
) -> None:
    try:
        hostname = validate_hostname(message.text or "")
    except ValidationError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return

    data = await state.get_data()
    preset = await asyncio.to_thread(
        _load_preset, db, int(data.get("preset_id", 0)), account_id_of(bot_account)
    )
    if preset is None:
        await state.clear()
        await message.answer(texts.error_message("Preset tidak ditemukan.", "Ketik /presets untuk memuat ulang."))
        return

    # Validasi zone/plan/template lebih dulu, tanpa mewajibkan SSH key:
    # bila DEFAULT_SSH_PUBLIC_KEY kosong, key diminta ke pengguna.
    try:
        base_spec = await service.resolve_spec(
            hostname=hostname,
            zone=preset.zone,
            plan=preset.plan,
            template_uuid=preset.template_uuid,
            storage_size_gb=preset.storage_size_gb,
            ssh_public_keys=service.settings.default_ssh_keys,
            create_password=True,  # lewati kewajiban key; dicek di langkah berikut
        )
    except ValidationError as error:
        # Preset bisa kedaluwarsa (zone/plan/template berubah). Jangan diamkan.
        await message.answer(
            texts.error_message(
                f"Preset {preset.name} tidak bisa dipakai: {error.message}",
                "Perbarui preset di dashboard web, atau gunakan /create.",
            )
        )
        return

    await state.update_data(
        zone=base_spec.zone,
        plan=base_spec.plan,
        template_uuid=base_spec.template_uuid,
        template_title=preset.template_title,
        storage_size_gb=base_spec.storage_size_gb,
        hostname=base_spec.hostname,
    )

    if service.settings.default_ssh_keys:
        await state.update_data(
            ssh_public_keys="\n".join(base_spec.ssh_public_keys),
            create_password=False,
        )
        await _to_summary(state, service, message)
        return

    await state.set_state(PresetFlow.ssh)
    await message.answer(
        texts.ssh_prompt(has_default_key=False),
        reply_markup=keyboards.back_cancel(back="presets"),
    )


@router.callback_query(PresetFlow.ssh, F.data == "act:ssh:password")
async def cb_preset_password(
    callback: CallbackQuery, state: FSMContext, service: UpCloudService
) -> None:
    await state.update_data(ssh_public_keys="", create_password=True)
    await safe_answer(callback, "Password sementara akan ditampilkan sekali")
    await _to_summary(state, service, callback)


@router.message(PresetFlow.ssh)
async def msg_preset_ssh(
    message: Message, state: FSMContext, service: UpCloudService
) -> None:
    try:
        keys = validate_ssh_public_keys((message.text or "").splitlines())
    except ValidationError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    if not keys:
        await message.answer("Tidak ada SSH key yang terbaca. Kirim key atau tekan tombol di atas.")
        return
    await state.update_data(ssh_public_keys="\n".join(keys), create_password=False)
    await _to_summary(state, service, message)


async def _to_summary(
    state: FSMContext, service: UpCloudService, target: Message | CallbackQuery
) -> None:
    """Pindah ke state konfirmasi wizard agar idempotensi & ringkasan sama."""
    await state.set_state(CreateFlow.confirm)
    await send_summary(target, state, service)
