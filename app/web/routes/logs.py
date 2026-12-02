"""Log aktivitas: baca saja, dengan filter dan paginasi.

Dua tampilan:

- **Per akun** (bawaan): hanya log akun yang sedang dibuka (`/a/{slug}/logs`).
  Aktivitas akun lain bukan urusan halaman ini.
- **Lintas akun** (`/a/{slug}/logs?akun=semua`): satu daftar gabungan semua akun,
  untuk admin yang perlu melihat riwayat seluruh instalasi. Setiap baris diberi
  penanda akun karena `activity_logs.id` berurutan global — tanpa penanda,
  baris dari akun berbeda tampak seperti satu urutan yang sama.
"""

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

# Nilai filter akun: "" = akun aktif, "semua" = lintas akun, atau slug tertentu.
ALL_ACCOUNTS = "semua"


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


def _account_choices(request: Request) -> list[dict[str, str]]:
    """Daftar akun untuk pemilih di halaman log (kosong di mode satu akun)."""
    active = getattr(request.state, "account", None)
    registry = getattr(request.app.state, "registry", None)
    if active is None or not active.multi or registry is None:
        return []
    try:
        snapshots = registry.store.list_snapshots()
    except Exception:  # pragma: no cover - DB belum siap
        return []
    return [{"slug": item.slug, "label": item.label or item.slug} for item in snapshots]


def _resolve_account_filter(
    request: Request, akun: str
) -> tuple[int | None, str]:
    """Tentukan filter akun untuk query.

    Mengembalikan `(account_id, mode)` dengan mode `"satu"` atau `"lintas"`.
    Nilai yang tidak dikenal diabaikan (kembali ke akun aktif) supaya URL aneh
    tidak membuka data akun lain tanpa sengaja.
    """
    if akun == ALL_ACCOUNTS:
        return None, "lintas"
    if akun:
        registry = getattr(request.app.state, "registry", None)
        if registry is not None:
            snapshot = registry.store.get_by_slug(akun)
            if snapshot is not None:
                return int(snapshot.id), "satu"
    return _account_id(request), "satu"


@router.get("/logs", response_class=HTMLResponse)
async def logs_list(
    request: Request,
    q: str = "",
    action: str = "",
    status: str = "",
    actor: str = "",
    days: str = "",
    akun: str = "",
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

    account_filter, account_mode = _resolve_account_filter(request, akun)
    akun = ALL_ACCOUNTS if account_mode == "lintas" else (akun if akun else "")

    filters = LogFilter(
        # `None` = semua akun (hanya bila diminta eksplisit lewat ?akun=semua).
        account_id=account_filter,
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
            "akun": akun,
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
        "account_choices": _account_choices(request),
        "account_filter": akun,
        "account_mode": account_mode,
        "account_names": _account_names(request),
    }
    return request.app.state.templates.TemplateResponse(request, "pages/logs.html", context)


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, action)


def _account_names(request: Request) -> dict[int, str]:
    """Peta `account_id` -> label akun, untuk penanda di tampilan lintas akun."""
    active = getattr(request.state, "account", None)
    registry = getattr(request.app.state, "registry", None)
    if active is None or not active.multi or registry is None:
        return {}
    try:
        snapshots = registry.store.list_snapshots()
    except Exception:  # pragma: no cover
        return {}
    return {item.id: (item.label or item.slug) for item in snapshots}
