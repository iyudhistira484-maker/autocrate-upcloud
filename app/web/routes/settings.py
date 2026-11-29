"""Pengaturan: status akun, batas lokal, preferensi form, cache referensi.

Tidak ada field untuk token atau password — nilai rahasia hanya dibaca dari
`.env` dan ditampilkan sebagai status "terisi"/"kosong".
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.errors import AppError, ValidationError
from app.core.formatting import format_memory
from app.core.validation import validate_storage_size
from app.db import repository as repo
from app.db.models import DEFAULT_ACCOUNT_ID
from app.db.session import Database
from app.upcloud.models import AccountInfo
from app.web.accounts import account_url
from app.web.deps import (
    add_flash,
    get_actor,
    get_db,
    get_service,
    get_settings,
    page_context,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _account_id(request: Request) -> int:
    """Setelan disimpan per akun; tanpa multi-akun selalu akun bawaan."""
    active = getattr(request.state, "account", None)
    if active is not None and active.snapshot is not None:
        return int(active.snapshot.id)
    return DEFAULT_ACCOUNT_ID


def _read(db: Database, account_id: int = DEFAULT_ACCOUNT_ID) -> dict[str, str]:
    with db.begin() as session:
        return repo.get_settings_map(session, account_id=account_id)


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> Response:
    service = await get_service(request)
    settings = get_settings(request)
    db = get_db(request)

    account: AccountInfo | None = None
    account_error = ""
    account_detail = ""
    try:
        account = await service.get_account()
    except AppError as error:
        account_error = error.message
        account_detail = error.detail

    cache = service.cache.snapshot()
    saved = await asyncio.to_thread(_read, db, _account_id(request))

    zones = []
    plans = []
    templates = []
    load_error = ""
    try:
        zones = [zone for zone in await service.list_zones() if zone.public]
        plans = [plan for plan in await service.list_plans() if plan.current_offering]
        templates = await service.list_templates()
    except AppError as error:
        load_error = error.message

    limits = account.resource_limits if account else {}
    limit_parts = []
    if limits.get("cores") is not None:
        limit_parts.append(f"{limits['cores']} vCPU")
    if limits.get("memory") is not None:
        limit_parts.append(format_memory(limits["memory"]))
    if limits.get("storage_total") is not None:
        # `storage_total` dalam MiB -> tampilkan sebagai GB agar cocok dengan UI lain.
        limit_parts.append(f"{int(limits['storage_total']) // 1024} GB storage")

    context = {
        **page_context(request, active_nav="settings"),
        "account": account,
        "account_error": account_error,
        "account_detail": account_detail,
        "limit_parts": limit_parts,
        "cache": cache,
        "cache_ttl": settings.upcloud_cache_ttl_seconds,
        "saved": saved,
        "zones": zones,
        "plans": plans,
        "templates": templates,
        "load_error": load_error,
        "has_default_key": bool(settings.default_ssh_keys),
        "config": {
            "max_servers": settings.max_servers,
            "min_credits": settings.min_credits_required,
            "max_monthly_cost": settings.max_monthly_cost,
            "dry_run": service.is_dry_run(),
            "timezone": settings.display_timezone,
            "currency": settings.display_currency,
            "cache_ttl": settings.upcloud_cache_ttl_seconds,
            "state_timeout": settings.server_state_timeout_seconds,
            "session_max_age": settings.session_max_age_seconds,
            "public_base_url": settings.public_base_url,
        },
    }
    return request.app.state.templates.TemplateResponse(request, "pages/settings.html", context)


@router.post("/settings", response_class=HTMLResponse)
async def settings_save(
    request: Request,
    zone: str = Form(""),
    plan: str = Form(""),
    template_uuid: str = Form(""),
    storage_size_gb: str = Form(""),
) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)

    try:
        zones = [item.id for item in await service.list_zones() if item.public]
        if zone and zone not in zones:
            raise ValidationError("Zone tidak tersedia.", field="zone")
        plans = [item.name for item in await service.list_plans() if item.current_offering]
        if plan and plan not in plans:
            raise ValidationError("Plan tidak sedang ditawarkan.", field="plan")
        templates = {item.uuid: item for item in await service.list_templates()}
        if template_uuid and template_uuid not in templates:
            raise ValidationError("Template tidak ditemukan.", field="template_uuid")
        size = 0
        if storage_size_gb:
            minimum = max(templates[template_uuid].size_gb, 10) if template_uuid in templates else 10
            size = validate_storage_size(storage_size_gb, minimum=minimum)
    except ValidationError as error:
        add_flash(request, error.message, level="danger")
        return RedirectResponse(account_url(request, "/settings"), status_code=303)

    values = {
        "default_zone": zone,
        "default_plan": plan,
        "default_template_uuid": template_uuid,
        "default_storage_size_gb": str(size) if size else "",
    }

    account_id = _account_id(request)

    def _save():
        with db.begin() as session:
            repo.set_settings(session, values, account_id=account_id)
            repo.add_log(
                session,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action="update_settings",
                status="ok",
                target_type="settings",
                target_id="prefs",
                target_label="preferensi form",
                message="default zone/plan/template/storage diperbarui",
                dry_run=service.is_dry_run(),
                account_id=account_id,
            )

    await asyncio.to_thread(_save)
    add_flash(request, "Preferensi form disimpan.")
    return RedirectResponse(account_url(request, "/settings"), status_code=303)


@router.post("/settings/cache/refresh", response_class=HTMLResponse)
async def settings_refresh_cache(request: Request) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)
    try:
        ages = await service.refresh_reference_data()
    except AppError as error:
        add_flash(
            request,
            f"Gagal memuat ulang data referensi: {error.message}",
            level="danger",
        )
        return RedirectResponse(account_url(request, "/settings"), status_code=303)

    account_id = _account_id(request)

    def _log():
        with db.begin() as session:
            repo.add_log(
                session,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action="refresh_cache",
                status="ok",
                target_type="settings",
                target_id="cache",
                target_label="cache referensi",
                message=f"dimuat ulang: {', '.join(sorted(ages))}",
                dry_run=service.is_dry_run(),
                account_id=account_id,
            )

    await asyncio.to_thread(_log)
    add_flash(request, "Data referensi dimuat ulang dari UpCloud.")
    return RedirectResponse(account_url(request, "/settings"), status_code=303)
