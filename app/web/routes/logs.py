"""Log aktivitas: baca saja, dengan filter dan paginasi."""

from __future__ import annotations

import asyncio
import math
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.db import repository as repo
from app.db.repository import LogFilter
from app.db.session import Database
from app.db.models import DEFAULT_ACCOUNT_ID
from app.web.accounts import account_url
from app.web.deps import get_db, get_settings, page_context

router = APIRouter()

ACTIONS = (
    "create_server",
    "destroy_server",
    "start_server",
    "stop_server",
    "restart_server",
    "create_preset",
    "update_preset",
    "delete_preset",
    "update_settings",
    "refresh_cache",
    "login",
)

ACTION_LABELS = {
    "create_server": "Buat VPS",
    "destroy_server": "Hapus VPS",
    "start_server": "Mulai VPS",
    "stop_server": "Hentikan VPS",
    "restart_server": "Mulai ulang VPS",
    "create_preset": "Buat preset",
    "update_preset": "Ubah preset",
    "delete_preset": "Hapus preset",
    "update_settings": "Ubah pengaturan",
    "refresh_cache": "Muat ulang cache",
    "login": "Masuk",
    "logout": "Keluar",
    "login_failed": "Gagal masuk",
}

PERIODS = (1, 7, 30, 90)


def _fetch(
    db: Database,
    *,
    filters: LogFilter,
    limit: int,
    offset: int,
):
    with db.begin() as session:
        return repo.list_logs(session, filters=filters, limit=limit, offset=offset)


def _account_id(request: Request) -> int:
    """Akun aktif; log tanpa akun (mode lama) memakai akun bawaan."""
    active = getattr(request.state, "account", None)
    if active is not None and active.snapshot is not None:
        return int(active.snapshot.id)
    return DEFAULT_ACCOUNT_ID


@router.get("/logs", response_class=HTMLResponse)
async def logs_list(
    request: Request,
    q: str = "",
    action: str = "",
    status: str = "",
    actor: str = "",
    days: str = "",
    page: int = 1,
) -> Response:
    db = get_db(request)
    settings = get_settings(request)
    page = max(page, 1)
    limit = settings.log_page_size

    # Nilai periode di luar daftar diabaikan (dan tidak lagi dipantulkan kembali
    # ke dropdown sebagai pilihan palsu).
    since_days = None
    if days.isdigit() and int(days) in PERIODS:
        since_days = int(days)
        days = str(int(days))
    else:
        days = ""

    filters = LogFilter(
        # Log dibatasi ke akun aktif: aktivitas akun lain bukan urusan halaman ini.
        account_id=_account_id(request),
        action=action or None,
        status=status if status in {"ok", "failed"} else None,
        actor_kind=actor if actor in {"web", "telegram", "system"} else None,
        search=q.strip() or None,
        since_days=since_days,
    )
    rows, total = await asyncio.to_thread(
        _fetch, db, filters=filters, limit=limit, offset=(page - 1) * limit
    )

    total_pages = max(1, math.ceil(total / limit))
    page = min(page, total_pages)
    if page * limit > total and total > 0:
        rows, total = await asyncio.to_thread(
            _fetch, db, filters=filters, limit=limit, offset=(page - 1) * limit
        )

    params = {
        key: value
        for key, value in {
            "q": q,
            "action": action,
            "status": status,
            "actor": actor,
            "days": days,
        }.items()
        if value
    }
    base_url = account_url(request, "/logs") + "?" + (urlencode(params) + "&" if params else "")

    context = {
        **page_context(request, active_nav="logs"),
        "rows": rows,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "first_index": (page - 1) * limit + 1 if total else 0,
        "last_index": min(page * limit, total),
        "base_url": base_url,
        "q": q,
        "action_filter": action,
        "status_filter": status,
        "actor_filter": actor,
        "days": days,
        "actions": [(value, ACTION_LABELS.get(value, value)) for value in ACTIONS],
        "periods": [(str(days_value), f"{days_value} hari terakhir") for days_value in PERIODS],
        "filters_active": bool(params),
        "action_label": lambda value: ACTION_LABELS.get(value, value),
    }
    return request.app.state.templates.TemplateResponse(request, "pages/logs.html", context)


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, action)
