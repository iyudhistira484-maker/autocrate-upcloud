"""Wizard /create: zone → plan → OS → storage → hostname → SSH → ringkasan → buat.

Catatan implementasi:
- `service` disuntikkan middleware sebagai argumen handler.
- `idempotency_key` dibuat sekali di awal wizard dan dipakai saat konfirmasi,
  sehingga klik dua kali pada tombol konfirmasi tidak membuat dua server.
- Password sementara tidak pernah masuk FSM `data`; ia hanya muncul dari
  `CreateResult.one_time_password` dan langsung dikirim ke pengguna.
"""

from __future__ import annotations

import asyncio
import logging
import uuid as uuidlib

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.helpers import (
    account_id_of,
    edit_or_send,
    find_plan,
    find_template,
    safe_answer,
)
from app.bot.states import CreateFlow
from app.core.config import get_settings
from app.core.errors import (
    AppError,
    DuplicateRequestError,
    InsufficientCreditsError,
    QuotaExceededError,
    UpCloudForbiddenError,
    UpCloudNotFoundError,
    ValidationError,
)
from app.core.formatting import format_currency
from app.core.validation import validate_hostname, validate_ssh_public_keys, validate_storage_size
from app.db import repository as repo
from app.db.session import Database
from app.upcloud.models import Plan, ServerDetail
from app.upcloud.service import Actor, ServerSpec, UpCloudService

logger = logging.getLogger(__name__)
router = Router(name="create")

PER_PAGE = 6


# ---------------------------------------------------------------------------
# Mulai
# ---------------------------------------------------------------------------
async def _mulai_wizard(
    message: Message | None,
    state: FSMContext,
    service: UpCloudService,
    *,
    edit: CallbackQuery | None = None,
) -> None:
    """Langkah pertama wizard, dipakai perintah /create dan tombol menu."""
    await state.clear()
    try:
        zones = await service.zona_terverifikasi()
        plans = [plan for plan in await service.list_plans() if plan.current_offering]
    except AppError as error:
        await _kirim(edit, message, texts.error_message(error.message, error.detail), None)
        return

    masalah = ""
    if not zones:
        masalah = "Tidak ada zone publik yang tersedia dari UpCloud."
    elif not plans:
        masalah = "Tidak ada plan yang ditawarkan UpCloud."

    if masalah:
        await _kirim(edit, message, masalah, None)
        return

    await state.set_state(CreateFlow.zone)
    await state.update_data(page=0, idempotency_key=uuidlib.uuid4().hex)
    await _kirim(edit, message, texts.zones_menu(), keyboards.zones(zones, page=0, per_page=PER_PAGE))


async def _kirim(
    edit: CallbackQuery | None, message: Message | None, teks: str, markup
) -> None:
    """Edit pesan lama bila datang dari tombol, kirim baru bila dari perintah."""
    if edit is not None:
        await edit_or_send(edit, teks, markup)
    elif message is not None:
        await message.answer(teks, reply_markup=markup, disable_web_page_preview=True)


@router.message(Command("create"))
async def cmd_create(message: Message, state: FSMContext, service: UpCloudService) -> None:
    await _mulai_wizard(message, state, service)


@router.callback_query(F.data == "act:create")
async def cb_create(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    """Tombol "Buat VPS" pada menu utama.

    Sebelumnya callback ini tidak punya penerima sama sekali: menekan tombol
    tidak melakukan apa pun (Telegram hanya menampilkan ikon jam lalu
    menghilang), dan wizard hanya bisa dimulai lewat /create.
    """
    await safe_answer(callback)
    await _mulai_wizard(None, state, service, edit=callback)


# ---------------------------------------------------------------------------
# Zone
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.zone, F.data.startswith("act:zonepage:"))
async def cb_zone_page(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    page = int(callback.data.rsplit(":", 1)[1])
    zones = await service.zona_terverifikasi()
    await state.update_data(page=page)
    await safe_answer(callback)
    await edit_or_send(callback, texts.zones_menu(), keyboards.zones(zones, page=page, per_page=PER_PAGE))


@router.callback_query(CreateFlow.zone, F.data.startswith("act:zone:"))
async def cb_zone(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    zone_id = callback.data.split(":", 2)[2]
    public_zones = {zone.id for zone in await service.zona_terverifikasi()}
    if zone_id not in public_zones:
        await safe_answer(callback, "Zone tidak tersedia", alert=True)
        return

    plans = [plan for plan in await service.list_plans() if plan.current_offering]
    general = [plan for plan in plans if plan.family == "general_purpose"] or plans
    cheapest_hint = None
    if general:
        cheapest = min(general, key=lambda p: (p.core_number, p.memory_mb))
        templates = await service.list_templates(zone=zone_id)
        linux = next((t for t in templates if not t.is_windows), templates[0] if templates else None)
        if linux is not None:
            estimate = await service.estimate_cost(
                ServerSpec(
                    hostname="contoh.local",
                    zone=zone_id,
                    plan=cheapest.name,
                    template_uuid=linux.uuid,
                    storage_size_gb=max(linux.size_gb, cheapest.storage_size_gb, 10),
                )
            )
            if estimate.available:
                cheapest_hint = (
                    f"{cheapest.name} mulai {format_currency(estimate.monthly_total, estimate.currency)}"
                )

    await state.update_data(zone=zone_id, page=0)
    await state.set_state(CreateFlow.plan)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.plan_menu(zone_id, cheapest_hint=cheapest_hint),
        keyboards.plans(plans, page=0, per_page=PER_PAGE),
    )


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.plan, F.data.startswith("act:planpage:"))
async def cb_plan_page(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    page = int(callback.data.rsplit(":", 1)[1])
    data = await state.get_data()
    plans = [plan for plan in await service.list_plans() if plan.current_offering]
    await state.update_data(page=page)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.plan_menu(str(data.get("zone", "")), cheapest_hint=None),
        keyboards.plans(plans, page=page, per_page=PER_PAGE),
    )


@router.callback_query(CreateFlow.plan, F.data.startswith("act:plansearch:"))
async def cb_plan_cari(callback: CallbackQuery, state: FSMContext) -> None:
    """UpCloud punya ~190 plan aktif: menelusuri 32 halaman tombol tidak masuk akal.

    Pencarian menerima nama ("2xCPU-4GB"), angka ("4gb", "8 core"), atau
    gabungan, lalu menampilkan hasilnya sebagai tombol.
    """
    await state.set_state(CreateFlow.plan_cari)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.plan_cari_prompt(),
        keyboards.back_cancel(back="plan"),
    )


@router.message(CreateFlow.plan_cari)
async def msg_plan_cari(message: Message, state: FSMContext, service: UpCloudService) -> None:
    kuery = (message.text or "").strip()
    if not kuery:
        await message.answer(texts.plan_cari_prompt(), reply_markup=keyboards.back_cancel(back="plan"))
        return
    plans = [plan for plan in await service.list_plans() if plan.current_offering]
    cocok = cari_plan(plans, kuery)
    await state.set_state(CreateFlow.plan)
    if not cocok:
        contoh = ", ".join(plan.name for plan in plans[:3])
        await message.answer(
            texts.error_message(
                f"Tidak ada plan yang cocok dengan \"{kuery}\".",
                f"Coba nama seperti {contoh}, atau angka seperti 4GB / 8 core. "
                "Kosongkan pencarian dengan tombol Kembali untuk melihat daftar.",
            ),
            reply_markup=keyboards.back_cancel(back="plan"),
        )
        return
    await message.answer(
        texts.plan_hasil(kuery, len(cocok)),
        reply_markup=keyboards.plans(cocok, page=0, per_page=PER_PAGE),
        disable_web_page_preview=True,
    )


def cari_plan(plans: list[Plan], kuery: str) -> list[Plan]:
    """Cocokkan plan dengan nama atau angka.

    "8gb" dan "4 core" harus menemukan plan yang sama dengan "8GB" dan
    "4xCPU", jadi pencocokan dilakukan pada bentuk ternormalisasi, bukan
    substring mentah.
    """
    q = kuery.strip().lower().replace(" ", "")
    if not q:
        return plans[:PER_PAGE]
    hasil: list[Plan] = []
    for plan in plans:
        nama = plan.name.lower().replace(" ", "")
        angka = f"{plan.memory_mb // 1024 if plan.memory_mb % 1024 == 0 else plan.memory_gb}gb"
        bentuk = {nama, f"{plan.core_number}core", f"{plan.core_number}xcpu", angka}
        if any(q in bentuk_item or q in nama for bentuk_item in bentuk):
            hasil.append(plan)
    hasil.sort(key=lambda p: (p.core_number, p.memory_mb))
    return hasil


@router.callback_query(CreateFlow.plan, F.data.startswith("act:back:zone"))
async def cb_back_zone(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    zones = await service.zona_terverifikasi()
    data = await state.get_data()
    page = int(data.get("page", 0) or 0)
    await state.set_state(CreateFlow.zone)
    await safe_answer(callback)
    await edit_or_send(callback, texts.zones_menu(), keyboards.zones(zones, page=page, per_page=PER_PAGE))


@router.callback_query(CreateFlow.plan, F.data.startswith("act:plan:"))
async def cb_plan(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    plan_name = callback.data.split(":", 2)[2]
    plan = await find_plan(service, plan_name)
    if plan is None or not plan.current_offering:
        await safe_answer(callback, "Plan tidak tersedia", alert=True)
        return
    data = await state.get_data()
    templates = await service.list_templates(zone=str(data.get("zone", "")) or None)
    if not templates:
        await safe_answer(callback, "Tidak ada template untuk zona ini", alert=True)
        return
    await state.update_data(plan=plan.name, page=0)
    await state.set_state(CreateFlow.os)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.os_menu(str(data.get("zone", ""))),
        keyboards.templates(templates, page=0, per_page=PER_PAGE),
    )


# ---------------------------------------------------------------------------
# OS
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.os, F.data.startswith("act:ospage:"))
async def cb_os_page(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    page = int(callback.data.rsplit(":", 1)[1])
    data = await state.get_data()
    templates = await service.list_templates(zone=str(data.get("zone", "")) or None)
    await state.update_data(page=page)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.os_menu(str(data.get("zone", ""))),
        keyboards.templates(templates, page=page, per_page=PER_PAGE),
    )


@router.callback_query(CreateFlow.os, F.data.startswith("act:back:plan"))
async def cb_back_plan(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    data = await state.get_data()
    plans = [plan for plan in await service.list_plans() if plan.current_offering]
    await state.set_state(CreateFlow.plan)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.plan_menu(str(data.get("zone", "")), cheapest_hint=None),
        keyboards.plans(plans, page=0, per_page=PER_PAGE),
    )


@router.callback_query(CreateFlow.os, F.data.startswith("act:os:"))
async def cb_os(callback: CallbackQuery, state: FSMContext, service: UpCloudService) -> None:
    template_uuid = callback.data.split(":", 2)[2]
    template = await find_template(service, template_uuid)
    if template is None:
        await safe_answer(callback, "Template tidak ditemukan", alert=True)
        return
    await state.update_data(
        template_uuid=template.uuid,
        template_title=template.title,
        storage_size_gb=max(template.size_gb, 10),
    )
    await state.set_state(CreateFlow.storage)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.storage_prompt(template.size_gb, max(template.size_gb, 10)),
        keyboards.storage(),
    )


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.storage, F.data == "act:storage:next")
async def cb_storage_default(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    size = max(int(data.get("storage_size_gb", 0) or 0), 10)
    await state.update_data(storage_size_gb=size)
    await state.set_state(CreateFlow.hostname)
    await safe_answer(callback)
    await edit_or_send(callback, texts.hostname_prompt(), keyboards.back_cancel(back="os"))


@router.message(CreateFlow.storage)
async def msg_storage(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    minimum = max(int(data.get("storage_size_gb", 10) or 10), 10)
    try:
        size = int((message.text or "").strip())
    except ValueError:
        await message.answer("Ukuran storage harus angka bulat dalam GB, misalnya 25.")
        return
    try:
        size = validate_storage_size(size, minimum=minimum)
    except ValidationError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    await state.update_data(storage_size_gb=size)
    await state.set_state(CreateFlow.hostname)
    await message.answer(texts.hostname_prompt(), reply_markup=keyboards.back_cancel(back="storage"))


# ---------------------------------------------------------------------------
# Hostname
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.hostname, F.data == "act:back:storage")
async def cb_back_storage(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    template_size = int(data.get("storage_size_gb", 10) or 10)
    await state.set_state(CreateFlow.storage)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        texts.storage_prompt(template_size, max(template_size, 10)),
        keyboards.storage(),
    )


@router.message(CreateFlow.hostname)
async def msg_hostname(message: Message, state: FSMContext) -> None:
    try:
        hostname = validate_hostname(message.text or "")
    except ValidationError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    await state.update_data(hostname=hostname)
    await state.set_state(CreateFlow.ssh)
    has_default = bool(get_settings().default_ssh_keys)
    await message.answer(texts.ssh_prompt(has_default), reply_markup=keyboards.ssh(has_default_key=has_default))


# ---------------------------------------------------------------------------
# SSH
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.ssh, F.data == "act:ssh:default")
async def cb_ssh_default(
    callback: CallbackQuery, state: FSMContext, service: UpCloudService
) -> None:
    keys = get_settings().default_ssh_keys
    if not keys:
        await safe_answer(callback, "Key default belum diatur di .env", alert=True)
        return
    await state.update_data(ssh_public_keys="\n".join(keys), create_password=False)
    await safe_answer(callback)
    await send_summary(callback, state, service)


@router.callback_query(CreateFlow.ssh, F.data == "act:ssh:password")
async def cb_ssh_password(
    callback: CallbackQuery, state: FSMContext, service: UpCloudService
) -> None:
    await state.update_data(ssh_public_keys="", create_password=True)
    await safe_answer(callback, "Password sementara akan ditampilkan sekali")
    await send_summary(callback, state, service)


@router.callback_query(CreateFlow.ssh, F.data == "act:back:hostname")
async def cb_back_hostname(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CreateFlow.hostname)
    await safe_answer(callback)
    await edit_or_send(callback, texts.hostname_prompt(), keyboards.back_cancel(back="storage"))


@router.message(CreateFlow.ssh)
async def msg_ssh_keys(message: Message, state: FSMContext, service: UpCloudService) -> None:
    try:
        keys = validate_ssh_public_keys((message.text or "").splitlines())
    except ValidationError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return
    if not keys:
        await message.answer("Tidak ada SSH key yang terbaca. Kirim key atau gunakan tombol di atas.")
        return
    await state.update_data(ssh_public_keys="\n".join(keys), create_password=False)
    await send_summary(message, state, service)


# ---------------------------------------------------------------------------
# Ringkasan
# ---------------------------------------------------------------------------
async def _summary_text(service: UpCloudService, data: dict) -> tuple[str, ServerSpec]:
    spec = await service.resolve_spec(
        hostname=str(data.get("hostname", "")),
        zone=str(data.get("zone", "")),
        plan=str(data.get("plan", "")),
        template_uuid=str(data.get("template_uuid", "")),
        storage_size_gb=int(data.get("storage_size_gb", 0) or 0),
        ssh_public_keys=str(data.get("ssh_public_keys", "")),
        create_password=bool(data.get("create_password", False)),
    )
    estimate = await service.estimate_cost(spec)
    text = texts.summary(
        hostname=spec.hostname,
        zone=spec.zone,
        plan=spec.plan,
        os_title=str(data.get("template_title", "")),
        storage_gb=spec.storage_size_gb,
        ssh_count=len(spec.ssh_public_keys),
        estimate=estimate,
        dry_run=service.is_dry_run(),
    )
    return text, spec


async def send_summary(
    target: Message | CallbackQuery, state: FSMContext, service: UpCloudService
) -> None:
    data = await state.get_data()
    try:
        text, _ = await _summary_text(service, data)
    except AppError as error:
        if isinstance(target, CallbackQuery):
            await edit_or_send(target, texts.error_message(error.message, error.detail))
        else:
            await target.answer(texts.error_message(error.message, error.detail))
        return
    await state.set_state(CreateFlow.confirm)
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text, keyboards.summary())
    else:
        await target.answer(text, reply_markup=keyboards.summary(), disable_web_page_preview=True)


@router.callback_query(CreateFlow.confirm, F.data == "act:back:ssh")
async def cb_back_ssh(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CreateFlow.ssh)
    has_default = bool(get_settings().default_ssh_keys)
    await safe_answer(callback)
    await edit_or_send(
        callback, texts.ssh_prompt(has_default), keyboards.ssh(has_default_key=has_default)
    )


# ---------------------------------------------------------------------------
# Konfirmasi & pembuatan
# ---------------------------------------------------------------------------
@router.callback_query(CreateFlow.confirm, F.data == "act:create:confirm")
async def cb_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    bot_account=None,
) -> None:
    account_id = account_id_of(bot_account)
    data = await state.get_data()
    key = str(data.get("idempotency_key") or uuidlib.uuid4().hex)

    # Cegah klik dua kali: kunci klaim di DB. Bila sudah `done`, tampilkan hasil lama.
    try:
        with db.begin() as session:
            row, exists = repo.begin_idempotent_action(
                session,
                key=key,
                actor_kind=actor.kind,
                actor_id=actor.id,
                **({"account_id": account_id} if account_id else {}),
            )
        if exists and row.state == "done" and row.server_uuid:
            await safe_answer(callback, "Permintaan ini sudah diproses", alert=True)
            await callback.bot.send_message(
                callback.from_user.id,
                texts.error_message(
                    "Permintaan pembuatan ini sudah diproses sebelumnya.",
                    f"Server: {row.server_uuid}. Buka /list untuk melihatnya.",
                ),
                disable_web_page_preview=True,
            )
            return
        if exists and row.state == "pending":
            # Klik kedua saat aksi pertama masih berjalan: tidak ada aksi baru.
            await safe_answer(callback, "Pembuatan sedang berjalan", alert=True)
            return
    except Exception:  # pragma: no cover - DB sementara tidak tersedia
        logger.exception("gagal memakai kunci idempotensi")

    await safe_answer(callback)
    try:
        _, spec = await _summary_text(service, data)
    except AppError as error:
        await edit_or_send(callback, texts.error_message(error.message, error.detail))
        return

    await state.set_state(CreateFlow.confirm)
    await _run_creation(
        target=callback,
        state=state,
        service=service,
        db=db,
        actor=actor,
        spec=spec,
        key=key,
        account_id=account_id,
    )


async def _run_creation(
    *,
    target: Message | CallbackQuery,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    spec: ServerSpec,
    key: str,
    account_id: int | None = None,
) -> None:
    bot = target.bot
    chat_id = (target.from_user.id if target.from_user else None) or getattr(
        getattr(target, "chat", None), "id", None
    )
    progress_message = None
    try:
        progress_message = await bot.send_message(
            chat_id,
            texts.creation_progress("mengirim permintaan", 0, "menunggu"),
            disable_web_page_preview=True,
        )
    except Exception:  # pragma: no cover
        progress_message = None

    stages_done: list[str] = []

    async def on_progress(server: ServerDetail, elapsed: float) -> None:
        stage = "membuat server"
        if server.state == "maintenance":
            stage = "menyiapkan disk dan jaringan"
        elif server.state == "started":
            stage = "server berjalan"
        if progress_message is not None and stage not in stages_done:
            stages_done.append(stage)
            try:
                await progress_message.edit_text(
                    texts.creation_progress(stage, elapsed, server.state or "menunggu"),
                    disable_web_page_preview=True,
                )
            except Exception:  # pragma: no cover
                pass

    result = None
    try:
        result = await service.create_server(spec, actor, idempotency_key=key)
        # Username login diambil dari template agar tidak menebak.
        template = await find_template(service, spec.template_uuid)
        username = "Administrator" if template is not None and template.is_windows else "root"

        server = await service.wait_until_started(
            result.server.uuid,
            on_progress=on_progress,
            timeout_seconds=float(service.settings.server_state_timeout_seconds),
        )
    except (QuotaExceededError, InsufficientCreditsError) as error:
        await _gagal_dengan_daftar(
            progress_message=progress_message, state=state, service=service, db=db,
            actor=actor, spec=spec, key=key, error=error, account_id=account_id,
        )
        return
    except UpCloudForbiddenError as error:
        await _gagal_zona(
            progress_message=progress_message, state=state, service=service, db=db,
            actor=actor, spec=spec, key=key, error=error, account_id=account_id,
        )
        return
    except UpCloudNotFoundError as error:
        await _gagal_404(
            progress_message=progress_message, state=state, service=service, db=db,
            actor=actor, spec=spec, key=key, error=error, result=result,
            account_id=account_id,
        )
        return
    except DuplicateRequestError as error:
        await _finish_progress(progress_message, texts.error_message(error.message, error.detail))
        await _finish_key(db, key, "failed", account_id=account_id)
        await _log(
            db, actor, "create_server", "failed", spec.hostname, error.message, service,
            account_id=account_id,
        )
        await state.clear()
        return
    except AppError as error:
        await _finish_progress(progress_message, texts.error_message(error.message, error.detail))
        await _finish_key(db, key, "failed", account_id=account_id)
        await _log(
            db, actor, "create_server", "failed", spec.hostname, error.message, service,
            account_id=account_id,
        )
        await state.clear()
        return
    except Exception as error:  # pragma: no cover - jaring terakhir
        logger.exception("pembuatan server gagal")
        await _finish_progress(
            progress_message,
            texts.error_message("Pembuatan gagal karena kesalahan tak terduga.", type(error).__name__),
        )
        await _finish_key(db, key, "failed", account_id=account_id)
        await _log(
            db, actor, "create_server", "failed", spec.hostname, type(error).__name__, service,
            account_id=account_id,
        )
        await state.clear()
        return

    await _finish_key(db, key, "done", server.uuid, account_id)
    try:
        with db.begin() as session:
            repo.register_created_server(
                session,
                uuid=server.uuid,
                title=server.title,
                hostname=server.hostname,
                zone=server.zone,
                plan=server.plan,
                template_uuid=spec.template_uuid,
                storage_size_gb=spec.storage_size_gb,
                actor_kind=actor.kind,
                actor_id=actor.id,
                **({"account_id": account_id} if account_id else {}),
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal mencatat registry server")

    await _log(
        db,
        actor,
        "create_server",
        "ok",
        spec.hostname,
        f"{server.uuid} {server.zone} {spec.plan} {spec.storage_size_gb}GB",
        service,
        target_id=server.uuid,
        account_id=account_id,
    )
    await _finish_progress(
        progress_message,
        texts.login_instructions(server, username=username, password=result.one_time_password),
        markup=keyboards.after_login(),
    )
    await state.clear()


async def _gagal_dengan_daftar(
    *,
    progress_message,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    spec: ServerSpec,
    key: str,
    error: AppError,
    account_id: int | None = None,
) -> None:
    """Gagal karena kuota: tampilkan pesannya **dan** keadaan terkini.

    Menyuruh "muat ulang daftar" tanpa menyebut angka hanya membuat pengguna
    menebak. Angka diambil ulang dari UpCloud saat itu juga.
    """
    teks = texts.error_message(error.message, error.detail)
    try:
        precheck = await service.check_can_create(spec)
        teks = f"{teks}\n\n{texts.precheck_ringkas(precheck)}"
    except AppError:
        pass
    await _finish_progress(progress_message, teks)
    await _finish_key(db, key, "failed", account_id=account_id)
    await _log(
        db, actor, "create_server", "failed", spec.hostname, error.message, service,
        account_id=account_id,
    )
    await state.clear()


async def _gagal_zona(
    *,
    progress_message,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    spec: ServerSpec,
    key: str,
    error: AppError,
    account_id: int | None = None,
) -> None:
    """Zone ditolak untuk akun ini: catat, lalu tawarkan pilih zone lagi.

    Membiarkan pengguna mengulang dengan zone yang sama hanya mengulang
    kegagalan yang sama.
    """
    teks = texts.error_message(error.message, error.detail)
    if getattr(error, "error_code", None) in {"ZONE_FORBIDDEN_IN_TRIAL", "ZONE_FORBIDDEN"}:
        await service.catat_zona_ditolak(spec.zone)
        await state.set_state(CreateFlow.zone)
        await _finish_progress(progress_message, teks)
        if progress_message is not None:
            try:
                await progress_message.bot.send_message(
                    progress_message.chat.id,
                    texts.zones_menu(),
                    reply_markup=keyboards.zones(
                        await service.zona_terverifikasi(), page=0, per_page=PER_PAGE
                    ),
                )
            except Exception:  # pragma: no cover - tambahan bersifat best-effort
                pass
    else:
        await _finish_progress(progress_message, teks)
    await _finish_key(db, key, "failed", account_id=account_id)
    await _log(
        db, actor, "create_server", "failed", spec.hostname, error.message, service,
        account_id=account_id,
    )
    await state.clear()


async def _gagal_404(
    *,
    progress_message,
    state: FSMContext,
    service: UpCloudService,
    db: Database,
    actor: Actor,
    spec: ServerSpec,
    key: str,
    error: AppError,
    result,
    account_id: int | None = None,
) -> None:
    """404 saat membuat server: cari tahu apakah VPS-nya sebenarnya jadi.

    Kegagalan membaca status sesaat **bukan** kegagalan pembuatan. Bila VPS
    ternyata ada, pengguna harus tahu — bukan disuruh mencoba lagi dan
    berakhir dengan dua VPS.
    """
    teks = texts.error_message(error.message, error.detail)
    if result is not None and getattr(result, "server", None) is not None:
        dibuat = result.server
        ada = None
        try:
            ada = await service.get_server(dibuat.uuid)
        except AppError:
            ada = None
        if ada is not None:
            teks = texts.server_sudah_jadi(ada, spec)
            await _finish_key(db, key, "done", ada.uuid, account_id)
            await _log(
                db, actor, "create_server", "ok", spec.hostname, ada.uuid, service,
                target_id=ada.uuid, account_id=account_id,
            )
            await _finish_progress(progress_message, teks, markup=keyboards.after_login())
            await state.clear()
            return
    await _finish_progress(progress_message, teks)
    await _finish_key(db, key, "failed", account_id=account_id)
    await _log(
        db, actor, "create_server", "failed", spec.hostname, error.message, service,
        account_id=account_id,
    )
    await state.clear()


def _register_blocking(
    db: Database,
    server: ServerDetail,
    spec: ServerSpec,
    actor: Actor,
    account_id: int | None = None,
) -> None:
    try:
        with db.begin() as session:
            repo.register_created_server(
                session,
                uuid=server.uuid,
                title=server.title,
                hostname=server.hostname,
                zone=server.zone,
                plan=server.plan,
                template_uuid=spec.template_uuid,
                storage_size_gb=spec.storage_size_gb,
                actor_kind=actor.kind,
                actor_id=actor.id,
                **({"account_id": account_id} if account_id else {}),
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal mencatat registry server")


async def _finish_progress(message, text: str, markup=None) -> None:
    """Tampilkan hasil akhir. Bila edit gagal, kirim pesan baru agar tidak hilang."""
    if message is None:
        return
    try:
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
        return
    except Exception:
        logger.warning("edit pesan progres gagal; mengirim pesan baru")
    try:
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:  # pragma: no cover
        logger.exception("gagal mengirim hasil akhir pembuatan")


async def _finish_key(
    db: Database, key: str, state_value: str, server_uuid: str = "", account_id: int | None = None
) -> None:
    await asyncio.to_thread(_finish_key_blocking, db, key, state_value, server_uuid, account_id)


def _log_blocking(
    db: Database,
    actor: Actor,
    action: str,
    status: str,
    label: str,
    message: str,
    service: UpCloudService,
    *,
    target_id: str = "",
    account_id: int | None = None,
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


async def _log(
    db: Database,
    actor: Actor,
    action: str,
    status: str,
    label: str,
    message: str,
    service: UpCloudService,
    *,
    target_id: str = "",
    account_id: int | None = None,
) -> None:
    await asyncio.to_thread(
        _log_blocking,
        db,
        actor,
        action,
        status,
        label,
        message,
        service,
        target_id=target_id,
        account_id=account_id,
    )


def _finish_key_blocking(
    db: Database,
    key: str,
    state_value: str,
    server_uuid: str = "",
    account_id: int | None = None,
) -> None:
    try:
        with db.begin() as session:
            repo.finish_idempotent_action(
                session,
                key,
                state=state_value,
                server_uuid=server_uuid,
                **({"account_id": account_id} if account_id else {}),
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal menutup kunci idempotensi")
