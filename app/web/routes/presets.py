"""CRUD preset: daftar, buat, ubah, hapus.

Preset hanya mempercepat pengisian form; pembuatan VPS dari preset tetap lewat
halaman `/servers/new?preset=<id>` dan tetap butuh konfirmasi.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.errors import AppError, ValidationError
from app.db import repository as repo
from app.db.models import DEFAULT_ACCOUNT_ID
from app.web.accounts import account_url
from app.db.session import Database
from app.upcloud.service import UpCloudService
from app.web.deps import (
    add_flash,
    get_actor,
    get_db,
    get_service,
    page_context,
)
from app.web.forms import ParsedPreset, parse_preset_form

logger = logging.getLogger(__name__)
router = APIRouter()


def _render(request: Request, template: str, context: dict, *, status_code: int = 200) -> Response:
    merged = {**page_context(request, active_nav="presets"), **context}
    return request.app.state.templates.TemplateResponse(request, template, merged, status_code=status_code)


def _log(
    db: Database,
    actor,
    action: str,
    status: str,
    label: str,
    message: str,
    service: UpCloudService,
    account_id: int = DEFAULT_ACCOUNT_ID,
) -> None:
    try:
        with db.begin() as session:
            repo.add_log(
                session,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action=action,
                status=status,
                target_type="preset",
                target_id=label,
                target_label=label,
                message=message,
                dry_run=service.is_dry_run(),
                account_id=account_id,
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal menulis log preset")


async def _form_context(
    request: Request,
    *,
    form: dict[str, str],
    errors: dict[str, str] | None = None,
    preset_id: int | None = None,
    mode: str = "create",
    status_code: int = 200,
) -> Response:
    service = await get_service(request)
    context: dict = {
        "form": form,
        "errors": errors or {},
        "preset_id": preset_id,
        "mode": mode,
        "zones": [],
        "plans": [],
        "templates": [],
        "load_error": "",
        "estimate": None,
        "estimate_error": "",
    }
    try:
        context["zones"] = [zone for zone in await service.list_zones() if zone.public]
        context["plans"] = [plan for plan in await service.list_plans() if plan.current_offering]
        context["templates"] = await service.list_templates()
        from app.upcloud.service import ServerSpec

        if form.get("zone") and form.get("plan") and form.get("template_uuid"):
            try:
                spec = ServerSpec(
                    hostname="contoh.local",
                    zone=form["zone"],
                    plan=form["plan"],
                    template_uuid=form["template_uuid"],
                    storage_size_gb=int(form.get("storage_size_gb") or 10),
                )
                context["estimate"] = await service.estimate_cost(spec)
                if not context["estimate"].available:
                    context["estimate_error"] = context["estimate"].unavailable_reason or ""
            except (AppError, ValueError) as error:
                context["estimate_error"] = getattr(error, "message", "Estimasi belum bisa dihitung.")
    except AppError as error:
        context["load_error"] = error.message
    return _render(request, "pages/preset_form.html", context, status_code=status_code)


@router.get("/presets", response_class=HTMLResponse)
async def presets_list(request: Request) -> Response:
    db = get_db(request)
    presets = await asyncio.to_thread(_list, db, _account_id(request))
    return _render(request, "pages/presets.html", {"presets": presets})


def _account_id(request: Request) -> int:
    """Akun aktif (multi-akun) atau akun default; preset tidak boleh tercampur."""
    active = getattr(request.state, "account", None)
    if active is not None and active.snapshot is not None:
        return int(active.snapshot.id)
    return DEFAULT_ACCOUNT_ID


def _list(db: Database, account_id: int = DEFAULT_ACCOUNT_ID):
    with db.begin() as session:
        return repo.list_presets(session, account_id=account_id)


@router.get("/presets/new", response_class=HTMLResponse)
async def preset_new(request: Request) -> Response:
    service = await get_service(request)
    form: dict[str, str] = {}
    try:
        prefill = await service.prefill_defaults()
        form = {
            "zone": prefill.get("zone", ""),
            "plan": prefill.get("plan", ""),
            "template_uuid": prefill.get("template_uuid", ""),
            "storage_size_gb": prefill.get("storage_size_gb", "25"),
        }
    except AppError as error:
        add_flash(request, error.message, level="danger")
    return await _form_context(request, form=form)


@router.post("/presets/new")
async def preset_new_post(request: Request) -> Response:
    """Jaring pengaman: POST ke path form tidak boleh diserap rute detail.

    Tanpa rute ini, `POST /presets/new` cocok dengan `/presets/{preset_id}`
    dan pengguna menerima 422 JSON di aplikasi HTML. Form yang benar selalu
    mengirim ke `/presets`; bila ada yang salah kirim, kembalikan ke form.
    """
    add_flash(request, "Form preset belum terkirim. Periksa isian lalu simpan lagi.", level="warning")
    return RedirectResponse(account_url(request, "/presets/new"), status_code=303)


@router.post("/presets", response_class=HTMLResponse)
async def preset_create(request: Request) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)
    raw = {key: str(value) for key, value in (await request.form()).items() if isinstance(value, str)}

    try:
        parsed: ParsedPreset = await parse_preset_form(raw, service)
    except ValidationError as error:
        return await _form_context(
            request, form=raw, errors={(error.field or "name"): error.message}, status_code=422
        )

    account_id = _account_id(request)
    exists = await asyncio.to_thread(_by_name, db, parsed.values["name"], account_id)
    if exists is not None:
        return await _form_context(
            request,
            form=raw,
            errors={"name": "Nama preset sudah dipakai. Pilih nama lain."},
            status_code=422,
        )

    def _create():
        with db.begin() as session:
            return repo.create_preset(
                session,
                {
                    **parsed.values,
                    "account_id": account_id,
                    "storage_size_gb": int(parsed.values["storage_size_gb"]),
                    "created_by_kind": actor.kind,
                    "created_by_id": actor.id,
                },
            )

    preset = await asyncio.to_thread(_create)
    _log(db, actor, "create_preset", "ok", preset.name, f"preset #{preset.id} dibuat", service, account_id)
    add_flash(request, f"Preset “{preset.name}” disimpan.")
    return RedirectResponse(account_url(request, "/presets"), status_code=303)


def _by_name(db: Database, name: str, account_id: int = DEFAULT_ACCOUNT_ID):
    with db.begin() as session:
        return repo.get_preset_by_name(session, name, account_id=account_id)


@router.get("/presets/{preset_id}/edit", response_class=HTMLResponse)
async def preset_edit(request: Request, preset_id: int) -> Response:
    db = get_db(request)
    preset = await asyncio.to_thread(_get, db, preset_id, _account_id(request))
    if preset is None:
        add_flash(request, "Preset tidak ditemukan.", level="warning")
        return RedirectResponse(account_url(request, "/presets"), status_code=303)
    form = {
        "name": preset.name,
        "zone": preset.zone,
        "plan": preset.plan,
        "template_uuid": preset.template_uuid,
        "storage_size_gb": str(preset.storage_size_gb),
        "notes": preset.notes,
    }
    return await _form_context(request, form=form, preset_id=preset.id, mode="edit")


def _get(db: Database, preset_id: int, account_id: int = DEFAULT_ACCOUNT_ID):
    """`None` bila preset milik akun lain (mencegah akses silang lewat id)."""
    with db.begin() as session:
        return repo.get_preset(session, preset_id, account_id=account_id)


@router.post("/presets/{preset_id}", response_class=HTMLResponse)
async def preset_update(request: Request, preset_id: int) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)
    account_id = _account_id(request)
    preset = await asyncio.to_thread(_get, db, preset_id, account_id)
    if preset is None:
        add_flash(request, "Preset tidak ditemukan.", level="warning")
        return RedirectResponse(account_url(request, "/presets"), status_code=303)

    raw = {key: str(value) for key, value in (await request.form()).items() if isinstance(value, str)}
    try:
        parsed = await parse_preset_form(raw, service)
    except ValidationError as error:
        return await _form_context(
            request,
            form=raw,
            errors={(error.field or "name"): error.message},
            preset_id=preset_id,
            mode="edit",
            status_code=422,
        )

    other = await asyncio.to_thread(_by_name, db, parsed.values["name"], account_id)
    if other is not None and other.id != preset_id:
        return await _form_context(
            request,
            form=raw,
            errors={"name": "Nama preset sudah dipakai preset lain."},
            preset_id=preset_id,
            mode="edit",
            status_code=422,
        )

    def _update():
        with db.begin() as session:
            current = repo.get_preset(session, preset_id, account_id=account_id)
            assert current is not None
            return repo.update_preset(
                session,
                current,
                {**parsed.values, "storage_size_gb": int(parsed.values["storage_size_gb"])},
            )

    updated = await asyncio.to_thread(_update)
    _log(db, actor, "update_preset", "ok", updated.name, f"preset #{preset_id} diperbarui", service, account_id)
    add_flash(request, "Perubahan preset disimpan.")
    return RedirectResponse(account_url(request, "/presets"), status_code=303)


@router.post("/presets/{preset_id}/delete", response_class=HTMLResponse)
async def preset_delete(request: Request, preset_id: int) -> Response:
    db = get_db(request)
    service = await get_service(request)
    actor = get_actor(request)
    account_id = _account_id(request)
    preset = await asyncio.to_thread(_get, db, preset_id, account_id)
    if preset is None:
        add_flash(request, "Preset tidak ditemukan.", level="warning")
        return RedirectResponse(account_url(request, "/presets"), status_code=303)
    name = preset.name

    def _delete():
        with db.begin() as session:
            current = repo.get_preset(session, preset_id, account_id=account_id)
            if current is not None:
                repo.delete_preset(session, current)

    await asyncio.to_thread(_delete)
    _log(db, actor, "delete_preset", "ok", name, f"preset #{preset_id} dihapus", service, account_id)
    add_flash(request, f"Preset “{name}” dihapus.", level="info")
    return RedirectResponse(account_url(request, "/presets"), status_code=303)


@router.post("/presets/{preset_id}/use", response_class=HTMLResponse)
async def preset_use(request: Request, preset_id: int) -> Response:
    """Teruskan ke form pembuatan dengan nilai preset terisi."""
    db = get_db(request)
    preset = await asyncio.to_thread(_get, db, preset_id, _account_id(request))
    if preset is None:
        add_flash(request, "Preset tidak ditemukan.", level="warning")
        return RedirectResponse(account_url(request, "/presets"), status_code=303)
    add_flash(request, f"Preset “{preset.name}” dipakai. Periksa isian sebelum membuat VPS.", level="info")
    return RedirectResponse(account_url(request, f"/servers/new?preset={preset.id}"), status_code=303)
