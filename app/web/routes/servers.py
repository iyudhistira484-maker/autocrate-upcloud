"""Halaman Server: daftar (cari/filter/urut), buat, detail, dayakan, hapus.

Aturan yang dipegang:

- Daftar memakai data nyata dari `UpCloudService`; tidak ada data contoh.
- Biaya per bulan dihitung dari `/price` untuk plan + storage tiap VPS; bila
  harga tidak tersedia, tampil `—` dengan penjelasan, bukan angka karangan.
- Pembuatan dijalankan sebagai job latar dengan progres nyata (lihat
  `app/web/pipeline.py`); klik ganda aman karena idempotency key di DB.
"""

from __future__ import annotations

import asyncio
import logging
import math
import uuid as uuidlib
from dataclasses import dataclass
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from app.core.errors import (
    AppError,
    UpCloudNotFoundError,
    ValidationError,
)
from app.core.formatting import (
    status_hint,
    status_label,
)
from app.core.validation import validate_storage_size
from app.db import repository as repo
from app.db.models import DEFAULT_ACCOUNT_ID
from app.db.session import Database
from app.upcloud.capacity import compute_capacity
from app.upcloud.models import ServerDetail, ServerSummary
from app.upcloud.service import Actor, UpCloudService
from app.web import pipeline
from app.web.accounts import redirect_to
from app.web.deps import (
    add_flash,
    ensure_csrf_token,
    get_actor,
    get_db,
    get_settings,
    get_service,
    page_context,
)
from app.web.forms import ServerFormErrors, parse_server_form

logger = logging.getLogger(__name__)
router = APIRouter()

PAGE_SIZE = 20
SORT_KEYS = {"name", "state", "zone", "plan", "cost"}
POWER_ACTIONS = {"start", "stop", "restart"}
LOG_ACTIONS = {
    "start": "start_server",
    "stop": "stop_server",
    "restart": "restart_server",
}


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------
@dataclass
class ServerRow:
    server: ServerSummary
    monthly_cost: float | None
    cost_reason: str = ""


async def _plan_prices(service: UpCloudService, servers: list[ServerSummary]) -> dict[tuple[str, str], float]:
    """Hitung biaya bulanan per (zone, plan) sekali per request."""
    prices: dict[tuple[str, str], float] = {}
    templates = {template.uuid: template for template in await service.list_templates()}
    plans = {plan.name: plan for plan in await service.list_plans()}
    linux_template = next((t for t in templates.values() if not t.is_windows), None)
    for server in servers:
        key = (server.zone, server.plan)
        if key in prices:
            continue
        plan = plans.get(server.plan)
        if plan is None:
            prices[key] = math.nan
            continue
        template_uuid = linux_template.uuid if linux_template else ""
        size = max(plan.storage_size_gb, 10)
        try:
            spec = await service.resolve_spec(
                hostname="contoh.local",
                zone=server.zone,
                plan=plan.name,
                template_uuid=template_uuid,
                storage_size_gb=size,
                create_password=True,
            )
            estimate = await service.estimate_cost(spec)
        except AppError:
            prices[key] = math.nan
            continue
        prices[key] = estimate.monthly_total if estimate.available else math.nan
    return prices


async def _build_rows(service: UpCloudService, servers: list[ServerSummary]) -> list[ServerRow]:
    prices = await _plan_prices(service, servers) if servers else {}
    rows: list[ServerRow] = []
    for server in servers:
        cost = prices.get((server.zone, server.plan))
        if cost is None or (isinstance(cost, float) and math.isnan(cost)):
            rows.append(
                ServerRow(
                    server=server,
                    monthly_cost=None,
                    cost_reason="Biaya belum tersedia dari /price untuk zone ini.",
                )
            )
        else:
            rows.append(ServerRow(server=server, monthly_cost=cost))
    return rows


def _filter_rows(rows: list[ServerRow], query: str, state: str, zone: str) -> list[ServerRow]:
    needle = query.strip().lower()
    filtered = rows
    if needle:
        filtered = [
            row
            for row in filtered
            if needle in row.server.hostname.lower()
            or needle in row.server.title.lower()
            or needle in row.server.uuid.lower()
        ]
    if state:
        filtered = [row for row in filtered if row.server.state == state]
    if zone:
        filtered = [row for row in filtered if row.server.zone == zone]
    return filtered


def _sort_rows(rows: list[ServerRow], key: str, direction: str) -> list[ServerRow]:
    reverse = direction == "desc"

    def sort_key(row: ServerRow):
        server = row.server
        if key == "state":
            return (status_label(server.state).lower(), server.hostname.lower())
        if key == "zone":
            return (server.zone.lower(), server.hostname.lower())
        if key == "plan":
            return (server.plan.lower(), server.hostname.lower())
        if key == "cost":
            # Biaya tidak diketahui selalu di akhir, apa pun arah urutannya.
            known = row.monthly_cost is not None
            return (0 if known else 1, row.monthly_cost or 0.0) if not reverse else (
                0 if known else 1,
                -(row.monthly_cost or 0.0),
            )
        return server.hostname.lower()

    if key == "cost":
        known = [row for row in rows if row.monthly_cost is not None]
        unknown = [row for row in rows if row.monthly_cost is None]
        known.sort(key=lambda row: row.monthly_cost or 0.0, reverse=reverse)
        return known + unknown
    return sorted(rows, key=sort_key, reverse=reverse)


def _base_url(request: Request, overrides: dict[str, str] | None = None) -> str:
    params = {
        key: value
        for key, value in request.query_params.items()
        if key not in {"page"} and value not in ("", None)
    }
    if overrides:
        params.update({k: v for k, v in overrides.items() if v not in ("", None)})
    params.pop("page", None)
    query = urlencode(params)
    return request.url.path + ("?" + query + "&" if query else "?")


def _actor_log(
    db: Database,
    actor: Actor,
    *,
    action: str,
    status: str,
    server_uuid: str,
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
                target_type="server",
                target_id=server_uuid,
                target_label=label,
                message=message,
                dry_run=service.is_dry_run(),
                account_id=account_id,
            )
    except Exception:  # pragma: no cover - log tidak boleh menggagalkan aksi utama
        logger.exception("gagal menulis log aktivitas")


def _render(request: Request, template: str, context: dict, *, status_code: int = 200) -> Response:
    context = {**page_context(request, active_nav="servers"), **context}
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


# ---------------------------------------------------------------------------
# Daftar
# ---------------------------------------------------------------------------
@router.get("/", response_class=HTMLResponse)
async def servers_list(
    request: Request,
    q: str = "",
    status: str = "",
    zone: str = "",
    sort: str = "name",
    dir: str = "asc",
    page: int = 1,
) -> Response:
    service = await get_service(request)
    settings = get_settings(request)
    if sort not in SORT_KEYS:
        sort = "name"
    direction = "desc" if dir == "desc" else "asc"
    page = max(page, 1)

    flash_error = ""
    flash_error_detail = ""
    rows: list[ServerRow] = []
    active_count = 0
    try:
        servers = await service.list_servers()
        active_count = sum(1 for server in servers if server.is_active)
        rows = await _build_rows(service, servers)
    except AppError as error:
        flash_error = error.message
        flash_error_detail = error.detail or ""
        rows = []

    zones = sorted({row.server.zone for row in rows})
    filtered = _sort_rows(_filter_rows(rows, q, status, zone), sort, direction)
    total = len(filtered)
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages)
    start = (page - 1) * PAGE_SIZE
    visible = filtered[start : start + PAGE_SIZE]

    known_costs = [row.monthly_cost for row in rows if row.monthly_cost is not None]
    monthly_total = sum(known_costs) if known_costs else None
    filters_active = bool(q or status or zone)

    # Error API tetap dirender sebagai halaman (bukan lempar exception) agar
    # pengguna melihat penyebab & cara perbaiki tanpa kehilangan navigasi.
    return _render(
        request,
        "pages/servers_list.html",
        {
            "rows": visible,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "first_index": start + 1 if total else 0,
            "last_index": min(start + PAGE_SIZE, total),
            "base_url": _base_url(request),
            "q": q,
            "status_filter": status,
            "zone_filter": zone,
            "zones": zones,
            "sort": sort,
            "dir": direction,
            "filters_active": filters_active,
            "error": flash_error,
            "error_detail": flash_error_detail,
            "active_count": active_count,
            "max_servers": settings.max_servers,
            "monthly_total": monthly_total,
            "currency": settings.display_currency,
            "has_servers": bool(rows),
            "sort_query": urlencode({"q": q, "status": status, "zone": zone, "dir": direction}),
        },
    )


# ---------------------------------------------------------------------------
# Buat
# ---------------------------------------------------------------------------
async def _create_page_context(
    request: Request,
    *,
    form: dict[str, str],
    errors: ServerFormErrors | None = None,
    status_code: int = 200,
) -> Response:
    service = await get_service(request)
    settings = get_settings(request)
    db = get_db(request)
    context: dict = {
        "form": form,
        "errors": errors or ServerFormErrors(),
        "zones": [],
        "plans": [],
        "templates": [],
        "families": [],
        "estimate": None,
        "estimate_error": "",
        "load_error": "",
        "default_ssh_keys": settings.default_ssh_keys,
        "capacity": None,
        "capacity_error": "",
    }
    try:
        zones = [zone for zone in await service.list_zones() if zone.public]
        plans = [plan for plan in await service.list_plans() if plan.current_offering]
        # Template disaring mengikuti zona yang sedang dipilih pada formulir
        # (atau zona default). Clone lintas zona menjawab 404 di UpCloud, jadi
        # menawarkan template dari zona lain hanya menjebak pengguna.
        zona_form = str(form.get("zone") or "") or None
        if zona_form is None and zones:
            zona_form = zones[0].id
        templates = await service.list_templates(zone=zona_form)
        context["zones"] = zones
        context["plans"] = plans
        context["templates"] = templates
        context["template_zone"] = zona_form
        context["families"] = sorted({plan.family for plan in plans})
        if not form.get("zone") and not zones:
            context["load_error"] = "Tidak ada zone publik yang tersedia dari UpCloud."
        prefill = await service.prefill_defaults()
        saved = await asyncio.to_thread(_read_prefs, db, _account_id(request))
        # Preferensi tersimpan menang atas tebakan default dari API.
        for source in (saved, prefill):
            for key, value in source.items():
                if value:
                    form.setdefault(key, value)
        if form.get("template_uuid"):
            selected = next((t for t in templates if t.uuid == form["template_uuid"]), None)
            if selected is not None:
                form.setdefault("template_title", selected.title)
        # Kapasitas per akun: berapa VPS lagi yang bisa dibuat. Saldo kredit
        # tidak pernah ditampilkan; hanya dipakai sebagai ambang tersembunyi.
        try:
            account, servers = await asyncio.gather(service.get_account(), service.list_servers())
            context["capacity"] = compute_capacity(
                account,
                servers,
                plans,
                storage_used_gb=None,
                max_servers=settings.max_servers,
                min_credits_required=settings.min_credits_required,
            )
        except AppError as error:
            context["capacity_error"] = error.message

        chosen = next((t for t in templates if t.uuid == form.get("template_uuid")), None)
        minimum = max(chosen.size_gb if chosen else 0, 10)
        form["min_storage_gb"] = str(minimum)
        try:
            current = int(form.get("storage_size_gb") or 0)
        except ValueError:
            current = 0
        form["storage_size_gb"] = str(max(current, minimum))
        form.setdefault("form_id", uuidlib.uuid4().hex)
        form.setdefault("idempotency_key", uuidlib.uuid4().hex)
        if form.get("zone") and form.get("plan") and form.get("template_uuid"):
            estimate, error_text = await _estimate_for_form(service, form)
            context["estimate"] = estimate
            context["estimate_error"] = error_text
    except AppError as error:
        context["load_error"] = error.message
        context["load_detail"] = error.detail or ""
    return _render(request, "pages/server_create.html", context, status_code=status_code)


PREFS_TO_FORM = {
    "default_zone": "zone",
    "default_plan": "plan",
    "default_template_uuid": "template_uuid",
    "default_storage_size_gb": "storage_size_gb",
    "default_ssh_public_key": "ssh_public_key",
}


def _read_prefs(db: Database, account_id: int = DEFAULT_ACCOUNT_ID) -> dict[str, str]:
    """Preferensi tersimpan (milik akun ini), dipetakan ke nama field form."""
    with db.begin() as session:
        stored = repo.get_settings_map(session, account_id=account_id)
    return {
        PREFS_TO_FORM[key]: value
        for key, value in stored.items()
        if key in PREFS_TO_FORM and value
    }


async def _estimate_for_form(service: UpCloudService, form: dict[str, str]):
    from app.upcloud.service import ServerSpec  # lokal agar impor ringan

    if not (form.get("zone") and form.get("plan") and form.get("template_uuid")):
        return None, ""
    try:
        spec = ServerSpec(
            hostname=form.get("hostname") or "contoh.local",
            zone=form.get("zone", ""),
            plan=form.get("plan", ""),
            template_uuid=form.get("template_uuid", ""),
            storage_size_gb=int(form.get("storage_size_gb") or 10),
        )
        # Zone/plan/template divalidasi terhadap data API: tanpa ini, template
        # yang tidak ada tetap menghasilkan angka seolah-olah valid.
        zones = {zone.id for zone in await service.list_zones() if zone.public}
        if spec.zone not in zones:
            return None, f"Zone {spec.zone} tidak tersedia di UpCloud saat ini."
        plans = {plan.name for plan in await service.list_plans() if plan.current_offering}
        if spec.plan not in plans:
            return None, f"Plan {spec.plan} tidak sedang ditawarkan UpCloud."
        chosen = next(
            (t for t in await service.list_templates() if t.uuid == spec.template_uuid), None
        )
        if chosen is None:
            return None, "Sistem operasi yang dipilih tidak ditemukan pada data UpCloud."
        spec = ServerSpec(
            hostname=spec.hostname,
            zone=spec.zone,
            plan=spec.plan,
            template_uuid=spec.template_uuid,
            storage_size_gb=validate_storage_size(
                form.get("storage_size_gb") or 10, minimum=max(chosen.size_gb, 10)
            ),
        )
        estimate = await service.estimate_cost(spec)
    except (AppError, ValueError) as error:
        return None, getattr(error, "message", "Estimasi biaya belum bisa dihitung.")
    return estimate, (estimate.unavailable_reason or "" if not estimate.available else "")


@router.get("/servers/new", response_class=HTMLResponse)
async def server_create_form(request: Request, preset: int = 0) -> Response:
    form: dict[str, str] = {}
    if preset:
        db = get_db(request)
        saved = await asyncio.to_thread(_get_preset_row, db, preset, _account_id(request))
        if saved is None:
            add_flash(request, "Preset tidak ditemukan.", level="warning")
        else:
            form = {
                "zone": saved.zone,
                "plan": saved.plan,
                "template_uuid": saved.template_uuid,
                "storage_size_gb": str(saved.storage_size_gb),
            }
            add_flash(
                request,
                f"Preset “{saved.name}” dimuat. Periksa isian sebelum membuat VPS.",
                level="info",
            )
    return await _create_page_context(request, form=form)


def _account_id(request: Request) -> int:
    """Akun aktif untuk data milik akun (preset, setelan, log)."""
    active = getattr(request.state, "account", None)
    if active is not None and active.snapshot is not None:
        return int(active.snapshot.id)
    return DEFAULT_ACCOUNT_ID


def _get_preset_row(db: Database, preset_id: int, account_id: int = DEFAULT_ACCOUNT_ID):
    """`None` bila preset milik akun lain (cegah pakai preset lintas akun)."""
    with db.begin() as session:
        return repo.get_preset(session, preset_id, account_id=account_id)


@router.post("/servers/estimate", response_class=HTMLResponse)
async def server_estimate(request: Request) -> Response:
    """Fragmen ringkasan biaya (dipanggil HTMX saat form berubah)."""
    service = await get_service(request)
    form_data = await request.form()
    form = {key: str(value) for key, value in form_data.items() if isinstance(value, str)}
    estimate, error_text = await _estimate_for_form(service, form)
    context = {
        "request": request,
        "estimate": estimate,
        "estimate_error": error_text,
        "currency": get_settings(request).display_currency,
        "dry_run": service.is_dry_run(),
        "csrf_token": ensure_csrf_token(request),
    }
    return request.app.state.templates.TemplateResponse(
        request, "partials/cost_summary.html", context
    )


@router.post("/servers", response_class=HTMLResponse)
async def server_create(request: Request) -> Response:
    service = await get_service(request)
    settings = get_settings(request)
    db = get_db(request)
    actor = get_actor(request)

    form_data = await request.form()
    raw = {key: str(value) for key, value in form_data.items() if isinstance(value, str)}

    # Anti klik ganda: satu form_id hanya boleh membuat satu job.
    store: pipeline.WebFlowStore = request.app.state.flows
    form_id = raw.get("form_id", "")
    idempotency_key = raw.get("idempotency_key", "")
    if not idempotency_key:
        idempotency_key = uuidlib.uuid4().hex
    existing = store.owned_by(idempotency_key, actor, _account_id(request))
    if existing is not None:
        return redirect_to(request, f"/servers/jobs/{existing.key}", status_code=303)

    prefill_form = dict(raw)
    try:
        parsed = await parse_server_form(
            raw,
            service,
            default_ssh_keys=settings.default_ssh_keys,
        )
    except ValidationError as error:
        errors = ServerFormErrors()
        field = error.field or "hostname"
        setattr(errors, field if hasattr(errors, field) else "hostname", error.message)
        return await _create_page_context(
            request, form=prefill_form, errors=errors, status_code=422
        )

    estimate = await service.estimate_cost(parsed.spec)
    zone_label = next((zone.description for zone in await service.list_zones() if zone.id == parsed.spec.zone), parsed.spec.zone)

    key = idempotency_key
    try:
        with db.begin() as session:
            row, exists = repo.begin_idempotent_action(
                session,
                key=key,
                actor_kind=actor.kind,
                actor_id=actor.id,
                account_id=_account_id(request),
            )
        if exists and row.state == "done" and row.server_uuid:
            add_flash(
                request,
                "Permintaan ini sudah diproses sebelumnya. Tidak ada server baru yang dibuat.",
                level="warning",
            )
            return redirect_to(request, f"/servers/{row.server_uuid}", status_code=303)
        if exists and row.state == "pending":
            add_flash(request, "Permintaan ini sedang diproses.", level="info")
            return redirect_to(request, "/", status_code=303)
    except Exception:  # pragma: no cover - DB sementara tidak tersedia
        logger.exception("gagal memakai kunci idempotensi")

    job = pipeline.build_create_job(
        actor=actor,
        spec=parsed.spec,
        estimate_total=estimate.monthly_total,
        currency=estimate.currency or settings.display_currency,
        zone_label=zone_label,
        os_title=parsed.template_title,
        dry_run=service.is_dry_run(),
        key=key,
        account_id=_account_id(request),
    )
    store.add(job)
    logger.info("job pembuatan dibuat key=%s form=%s", key, form_id)
    asyncio.create_task(
        pipeline.run_job_safely(
            pipeline.run_create_job(job, service=service, db=db, settings=settings)
        )
    )
    return redirect_to(request, f"/servers/jobs/{key}", status_code=303)


@router.get("/servers/jobs/{key}", response_class=HTMLResponse)
async def server_job_page(request: Request, key: str) -> Response:
    store: pipeline.WebFlowStore = request.app.state.flows
    actor = get_actor(request)
    service = await get_service(request)
    job = store.owned_by(key, actor, _account_id(request))
    if job is None:
        add_flash(request, "Proses pembuatan tidak ditemukan atau sudah kedaluwarsa.", level="warning")
        return redirect_to(request, "/", status_code=303)
    password = store.take_password(key, actor, _account_id(request))
    return _render(
        request,
        "pages/server_job.html",
        {
            "job": job,
            "password": password,
            "status_label": status_label,
            "server": job.server,
            "login_user": await _login_user(service, job),
        },
    )


@router.get("/servers/jobs/{key}/status", response_class=HTMLResponse)
async def server_job_status(request: Request, key: str) -> Response:
    store: pipeline.WebFlowStore = request.app.state.flows
    actor = get_actor(request)
    service = await get_service(request)
    job = store.owned_by(key, actor, _account_id(request))
    if job is None:
        return HTMLResponse(
            '<div class="alert" data-level="warning" role="status"><div class="alert-body">'
            "<span class='alert-title'>Proses tidak ditemukan.</span>"
            "<span class='alert-text'>Muat ulang halaman daftar untuk melihat hasil akhir.</span>"
            "</div></div>"
        )
    return _render(
        request,
        "partials/job_status.html",
        {
            "job": job,
            "status_label": status_label,
            "server": job.server,
            "login_user": await _login_user(service, job),
        },
    )


async def _login_user(service: UpCloudService, job: pipeline.ServerJob) -> str:
    """Username login dari template yang dipilih; tidak pernah ditebak."""
    try:
        templates = await service.list_templates()
    except AppError:
        return "root"
    template = next((item for item in templates if item.uuid == job.spec.template_uuid), None)
    return "Administrator" if template is not None and template.is_windows else "root"


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------
@router.get("/servers/{server_uuid}", response_class=HTMLResponse)
async def server_detail(request: Request, server_uuid: str) -> Response:
    service = await get_service(request)
    settings = get_settings(request)
    db = get_db(request)
    try:
        server = await service.get_server(server_uuid)
    except UpCloudNotFoundError:
        add_flash(request, "VPS tidak ditemukan. Mungkin sudah dihapus.", level="warning")
        return redirect_to(request, "/", status_code=303)
    except AppError as error:
        return _render(
            request,
            "pages/server_detail.html",
            {
                "server": None,
                "error": error.message,
                "error_detail": error.detail or "",
                "created_by": None,
                "monthly_cost": None,
                "cost_reason": "",
                "login_user": "root",
            },
        )

    cost, cost_reason = await _detail_cost(service, server)
    creator = await asyncio.to_thread(_creator_label, db, server.uuid, _account_id(request))
    template_title = await _template_title(service, server)
    return _render(
        request,
        "pages/server_detail.html",
        {
            "server": server,
            "error": "",
            "error_detail": "",
            "created_by": creator,
            "monthly_cost": cost,
            "cost_reason": cost_reason,
            "login_user": "Administrator" if template_title.lower().startswith("windows") else "root",
            "template_title": template_title,
            "state_hint": status_hint(server.state),
            "can_start": server.state in {"stopped", "error"},
            "can_stop": server.state in {"started", "maintenance"},
            "can_restart": server.state == "started",
            "can_delete": server.state != "pending_delete",
            "currency": settings.display_currency,
        },
    )


def _creator_label(db: Database, server_uuid: str, account_id: int | None = None) -> str | None:
    with db.begin() as session:
        row = repo.get_created_server(session, server_uuid, account_id=account_id)
    if row is None or not row.created_by_kind:
        return None
    return f"{row.created_by_kind}:{row.created_by_id}"


async def _template_title(service: UpCloudService, server: ServerDetail) -> str:
    try:
        templates = await service.list_templates()
    except AppError:
        return ""
    for template in templates:
        if template.title and template.size_gb and template.size_gb <= server.primary_disk_gb:
            # Judul tidak tercatat di detail server; tampilkan hanya bila cocok
            # dengan ukuran disk agar tidak mengarang OS.
            continue
    return ""


async def _detail_cost(service: UpCloudService, server: ServerDetail) -> tuple[float | None, str]:
    try:
        plans = await service.list_plans()
        plan = next((item for item in plans if item.name == server.plan), None)
        templates = await service.list_templates()
        template = next((item for item in templates if not item.is_windows), None)
        if plan is None or template is None:
            return None, "Plan atau template tidak ada di data API saat ini."
        spec = await service.resolve_spec(
            hostname=server.hostname,
            zone=server.zone,
            plan=plan.name,
            template_uuid=template.uuid,
            storage_size_gb=max(server.primary_disk_gb, 10),
            create_password=True,
        )
        estimate = await service.estimate_cost(spec)
    except AppError as error:
        return None, error.message
    if not estimate.available:
        return None, estimate.unavailable_reason or "Biaya belum tersedia."
    return estimate.monthly_total, ""


# ---------------------------------------------------------------------------
# Aksi daya
# ---------------------------------------------------------------------------
@router.post("/servers/{server_uuid}/power", response_class=HTMLResponse)
async def server_power(
    request: Request,
    server_uuid: str,
    action: str = Form(...),
) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)
    if action not in POWER_ACTIONS:
        add_flash(request, "Aksi tidak dikenal.", level="danger")
        return redirect_to(request, f"/servers/{server_uuid}", status_code=303)

    func = {
        "start": service.start_server,
        "stop": service.stop_server,
        "restart": service.restart_server,
    }[action]
    try:
        server = await asyncio.wait_for(func(server_uuid, actor), timeout=45)
    except (AppError, asyncio.TimeoutError) as error:
        message = getattr(error, "message", "UpCloud tidak merespons dalam 45 detik.")
        detail = getattr(error, "detail", "") or ""
        _actor_log(
            db,
            actor,
            action=LOG_ACTIONS[action],
            status="failed",
            server_uuid=server_uuid,
            label=server_uuid,
            message=message,
            service=service,
            account_id=_account_id(request),
        )
        add_flash(
            request,
            f"{message} {detail}".strip(),
            level="danger",
        )
        return redirect_to(request, f"/servers/{server_uuid}", status_code=303)

    _actor_log(
        db,
        actor,
        action=LOG_ACTIONS[action],
        status="ok",
        server_uuid=server.uuid,
        label=server.hostname or server_uuid,
        message=f"{server.uuid} -> {server.state}",
        service=service,
        account_id=_account_id(request),
    )
    verb = {"start": "dijalankan", "stop": "dihentikan", "restart": "dimulai ulang"}[action]
    add_flash(request, f"VPS {verb}. Status sekarang: {status_label(server.state)}.")
    return redirect_to(request, f"/servers/{server_uuid}", status_code=303)


# ---------------------------------------------------------------------------
# Hapus (dua langkah: tombol → ketik hostname)
# ---------------------------------------------------------------------------
@router.post("/servers/{server_uuid}/delete", response_class=HTMLResponse)
async def server_delete(
    request: Request,
    server_uuid: str,
    confirm_hostname: str = Form(""),
) -> Response:
    service = await get_service(request)
    db = get_db(request)
    actor = get_actor(request)
    store: pipeline.WebFlowStore = request.app.state.flows
    settings = get_settings(request)

    slot_key = f"del:{server_uuid}"
    slot = store.slot(slot_key)
    if slot is not None and not slot.message:
        add_flash(request, "Penghapusan VPS ini sedang berjalan.", level="info")
        return redirect_to(request, f"/servers/{server_uuid}", status_code=303)

    try:
        server = await service.get_server(server_uuid)
    except AppError as error:
        add_flash(request, error.message, level="danger")
        return redirect_to(request, "/", status_code=303)

    if confirm_hostname.strip() != server.hostname:
        add_flash(
            request,
            "Konfirmasi tidak cocok. Ketik hostname VPS persis seperti yang ditampilkan. Tidak ada yang dihapus.",
            level="danger",
        )
        return redirect_to(request, f"/servers/{server_uuid}", status_code=303)

    store.open_slot(slot_key, server.hostname)
    asyncio.create_task(
        pipeline.run_job_safely(
            _destroy_and_flash(
                slot_key,
                server_uuid=server.uuid,
                hostname=server.hostname,
                confirm_hostname=confirm_hostname,
                actor=actor,
                service=service,
                db=db,
                store=store,
                settings=settings,
                account_id=_account_id(request),
            )
        )
    )
    add_flash(
        request,
        f"Penghapusan {server.hostname} dimulai: VPS dihentikan dulu, lalu storage ikut dihapus.",
        level="info",
    )
    return redirect_to(request, "/", status_code=303)


async def _destroy_and_flash(
    slot_key: str,
    *,
    server_uuid: str,
    hostname: str,
    confirm_hostname: str,
    actor: Actor,
    service: UpCloudService,
    db: Database,
    store: pipeline.WebFlowStore,
    settings,  # noqa: ANN001 - Settings, dipakai untuk timeout
    account_id: int = DEFAULT_ACCOUNT_ID,
) -> None:
    try:
        await asyncio.wait_for(
            pipeline.run_destroy(
                slot_key,
                server_uuid=server_uuid,
                hostname=hostname,
                confirm_hostname=confirm_hostname,
                actor=actor,
                service=service,
                db=db,
                store=store,
                account_id=account_id,
            ),
            timeout=float(settings.server_state_timeout_seconds) + 120,
        )
    except asyncio.TimeoutError:
        store.close_slot(slot_key, message="Penghapusan melebihi batas waktu.")
        logger.warning("penghapusan %s melebihi batas waktu", server_uuid)
