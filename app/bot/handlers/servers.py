"""/list: daftar, detail, start/stop/restart, dan hapus dengan konfirmasi hostname."""

from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.helpers import account_id_of, edit_or_send, safe_answer
from app.bot.states import DeleteFlow
from app.core.errors import AppError, UpCloudNotFoundError, ValidationError
from app.db import repository as repo
from app.db.session import Database
from app.upcloud.models import ServerDetail
from app.upcloud.service import Actor, UpCloudService

logger = logging.getLogger(__name__)
router = Router(name="servers")

PER_PAGE = 6


def _log(
    db: Database, actor: Actor, action: str, status: str, label: str, message: str, service: UpCloudService,
    *, target_id: str = "", account_id: int | None = None,
) -> None:
    try:
        with db.begin() as session:
            repo.add_log(
                session,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action=action,
                status=status,
                target_type="server",
                target_id=target_id,
                target_label=label,
                message=message,
                dry_run=service.is_dry_run(),
                account_id=account_id,
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal menulis log aktivitas")


async def _creator_label(db: Database, uuid: str, account_id: int | None = None) -> str | None:
    def _lookup() -> str | None:
        with db.begin() as session:
            row = repo.get_created_server(session, uuid, account_id=account_id)
        if row is None:
            return None
        return f"{row.created_by_kind}:{row.created_by_id}"

    try:
        return await asyncio.to_thread(_lookup)
    except Exception:  # pragma: no cover
        return None


# ---------------------------------------------------------------------------
# Daftar
# ---------------------------------------------------------------------------
@router.message(Command("list"))
async def cmd_list(message: Message, service: UpCloudService) -> None:
    try:
        servers = await service.list_servers()
        active = sum(1 for server in servers if server.is_active)
    except AppError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    await message.answer(
        texts.server_list(
            servers, active, service.settings.max_servers, page=0, per_page=PER_PAGE
        ),
        reply_markup=keyboards.servers(servers, page=0, per_page=PER_PAGE),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "act:list")
async def cb_list(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    await state.clear()
    try:
        servers = await service.list_servers()
        active = sum(1 for server in servers if server.is_active)
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.server_list(
            servers, active, service.settings.max_servers, page=0, per_page=PER_PAGE
        ),
        keyboards.servers(servers, page=0, per_page=PER_PAGE),
    )


@router.callback_query(F.data.startswith("act:listpage:"))
async def cb_list_page(callback: CallbackQuery, service: UpCloudService) -> None:
    try:
        page = int(callback.data.rsplit(":", 1)[1])
    except ValueError:  # pragma: no cover - data selalu dari keyboard kita
        page = 0
    try:
        servers = await service.list_servers()
        active = sum(1 for server in servers if server.is_active)
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.server_list(
            servers, active, service.settings.max_servers, page=page, per_page=PER_PAGE
        ),
        keyboards.servers(servers, page=page, per_page=PER_PAGE),
    )


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------
@router.callback_query(F.data.startswith("act:server:"))
async def cb_detail(
    callback: CallbackQuery, service: UpCloudService, db: Database, bot_account=None
) -> None:
    server_uuid = callback.data.split(":", 2)[2]
    try:
        server = await service.get_server(server_uuid)
    except UpCloudNotFoundError:
        await safe_answer(callback, "Server tidak ditemukan", alert=True)
        servers = await service.list_servers()
        await edit_or_send(
            callback,
            texts.server_list(
                servers,
                sum(1 for s in servers if s.is_active),
                service.settings.max_servers,
                page=0,
                per_page=PER_PAGE,
            ),
            keyboards.servers(servers, page=0, per_page=PER_PAGE),
        )
        return
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return

    account_id = account_id_of(bot_account)
    creator = await _creator_label(db, server.uuid, account_id)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.server_detail(server, created_by=creator),
        keyboards.server_actions(server.to_summary()),
    )


async def _tampilkan_daftar_terbaru(
    callback: CallbackQuery,
    service: UpCloudService,
    pesan: str,
    *,
    alert: str | None = None,
) -> None:
    """VPS sudah hilang: beri tahu sebabnya, lalu kirim daftar yang sudah segar.

    Dulu pengguna hanya melihat "Tidak berhasil / Sumber daya tidak ditemukan"
    tanpa jalan keluar, padahal solusinya cukup memuat ulang daftar.
    """
    if alert:
        await safe_answer(callback, alert, alert=True)
    else:
        await safe_answer(callback)
    try:
        servers = await service.list_servers()
        teks = f"{pesan}\n\n{texts.server_list(servers, sum(1 for s in servers if s.is_active), service.settings.max_servers, page=0, per_page=PER_PAGE)}"
        markup = keyboards.servers(servers, page=0, per_page=PER_PAGE)
    except AppError:  # pragma: no cover - daftar pun gagal
        teks, markup = pesan, keyboards.main_menu(dry_run=service.is_dry_run())
    await edit_or_send(callback, teks, markup)


# ---------------------------------------------------------------------------
# Aksi daya
# ---------------------------------------------------------------------------
async def _power(
    callback: CallbackQuery,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    action: str,
    account_id: int | None = None,
) -> None:
    server_uuid = callback.data.split(":", 2)[2]
    action_map = {
        "start": ("start_server", service.start_server),
        "stop": ("stop_server", service.stop_server),
        "restart": ("restart_server", service.restart_server),
    }
    log_action, func = action_map[action]
    try:
        server = await func(server_uuid, actor)
        server = await service.wait_for_state(server_uuid, server.state, timeout_seconds=30)
    except UpCloudNotFoundError:
        _log(
            db, actor, log_action, "failed", server_uuid, "server tidak ditemukan",
            service, target_id=server_uuid, account_id=account_id,
        )
        await _tampilkan_daftar_terbaru(
            callback, service, texts.server_hilang(server_uuid[:8])
        )
        return
    except AppError as error:
        _log(
            db, actor, log_action, "failed", server_uuid, error.message, service,
            target_id=server_uuid, account_id=account_id,
        )
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return

    _log(
        db, actor, log_action, "ok", server.hostname, f"{server.uuid} -> {server.state}",
        service, target_id=server.uuid, account_id=account_id,
    )
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.action_done(log_action, server, service.is_dry_run()),
        keyboards.server_actions(server.to_summary()),
    )


@router.callback_query(F.data.startswith("act:start:"))
async def cb_start(
    callback: CallbackQuery, service: UpCloudService, db: Database, actor: Actor, bot_account=None
) -> None:
    await _power(callback, service, db, actor, "start", account_id_of(bot_account))


@router.callback_query(F.data.startswith("act:stop:"))
async def cb_stop(
    callback: CallbackQuery, service: UpCloudService, db: Database, actor: Actor, bot_account=None
) -> None:
    await _power(callback, service, db, actor, "stop", account_id_of(bot_account))


@router.callback_query(F.data.startswith("act:restart:"))
async def cb_restart(
    callback: CallbackQuery, service: UpCloudService, db: Database, actor: Actor, bot_account=None
) -> None:
    await _power(callback, service, db, actor, "restart", account_id_of(bot_account))


# ---------------------------------------------------------------------------
# Hapus: dua langkah (tombol → ketik hostname)
# ---------------------------------------------------------------------------
@router.callback_query(F.data.startswith("act:delete:"))
async def cb_delete_prompt(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    server_uuid = callback.data.split(":", 2)[2]
    try:
        server = await service.get_server(server_uuid)
    except UpCloudNotFoundError:
        await _tampilkan_daftar_terbaru(callback, service, texts.server_hilang(server_uuid[:8]))
        return
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.deletion_confirm_prompt(server),
        keyboards.delete_confirm(server.to_summary()),
    )


@router.callback_query(F.data.startswith("act:deleteconfirm:"))
async def cb_delete_confirm(
    callback: CallbackQuery, state: FSMContext, service: UpCloudService
) -> None:
    server_uuid = callback.data.split(":", 2)[2]
    try:
        server = await service.get_server(server_uuid)
    except AppError as error:
        await safe_answer(callback)
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await state.set_state(DeleteFlow.prompt)
    await state.update_data(delete_uuid=server.uuid, delete_hostname=server.hostname)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.deletion_confirm_prompt(server),
        keyboards.back_cancel(back="list"),
    )


@router.callback_query(DeleteFlow.prompt, F.data == "act:back:list")
async def cb_delete_cancel(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    await state.clear()
    await safe_answer(callback)
    try:
        servers = await service.list_servers()
    except AppError as error:
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return
    await edit_or_send(
        callback,
        texts.server_list(
            servers,
            sum(1 for s in servers if s.is_active),
            service.settings.max_servers,
            page=0,
            per_page=PER_PAGE,
        ),
        keyboards.servers(servers, page=0, per_page=PER_PAGE),
    )


@router.message(DeleteFlow.prompt)
async def msg_delete_confirm(
    message: Message,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    bot_account=None,
) -> None:
    data = await state.get_data()
    server_uuid = str(data.get("delete_uuid", ""))
    expected = str(data.get("delete_hostname", ""))
    typed = (message.text or "").strip()

    if typed != expected:
        await message.answer(
            texts.error_message(
                "Konfirmasi tidak cocok.",
                f"Ketik hostname persis: <code>{expected}</code>. Ketik /list untuk kembali.",
            )
        )
        return

    progress = await message.answer(
        texts.deletion_progress(expected, "menghentikan server"),
        disable_web_page_preview=True,
    )

    async def on_progress(server: ServerDetail, elapsed: float) -> None:
        try:
            await progress.edit_text(
                texts.deletion_progress(expected, server.state or "menunggu"),
                disable_web_page_preview=True,
            )
        except Exception:  # pragma: no cover
            pass

    try:
        await service.destroy_server(server_uuid, typed, actor, on_progress=on_progress)
    except ValidationError as error:
        await state.clear()
        await _edit(progress, texts.error_message(error.message, error.detail))
        return
    except AppError as error:
        _log(
            db, actor, "delete_server", "failed", expected, error.message, service,
            target_id=server_uuid, account_id=account_id_of(bot_account),
        )
        await state.clear()
        await _edit(progress, texts.error_message(error.message, error.detail))
        return

    try:
        await asyncio.to_thread(_mark_destroyed, db, server_uuid)
    except Exception:  # pragma: no cover
        logger.exception("gagal menandai server terhapus")
    _log(
        db, actor, "delete_server", "ok", expected, server_uuid, service,
        target_id=server_uuid, account_id=account_id_of(bot_account),
    )
    await state.clear()
    multi = account_id_of(bot_account) is not None
    await _edit(
        progress,
        texts.deletion_done(expected, service.is_dry_run()),
        keyboards.main_menu(dry_run=service.is_dry_run(), multi_account=multi),
    )


async def _edit(message: Message, text: str, markup=None) -> None:
    try:
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:  # pragma: no cover
        try:
            await message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        except Exception:
            pass


def _mark_destroyed(db: Database, uuid: str) -> None:
    with db.begin() as session:
        repo.mark_server_destroyed(session, uuid)
