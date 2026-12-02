"""Dependensi bersama untuk route web: auth, CSRF, service, DB, dan flash.

Semua route dashboard memakai `APIRouter(dependencies=[Depends(require_admin),
Depends(csrf_guard)])`; `csrf_guard` tidak melakukan apa pun untuk method aman
(GET/HEAD/OPTIONS) sehingga aman dipasang di level router.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import MutableHeaders

from app.core.config import Settings
from app.core.errors import ForbiddenError
from app.db.session import Database
from app.upcloud.service import Actor, UpCloudService
from app.web.security import CSRF_FORM_FIELD, CSRF_HEADER, CSRF_SESSION_KEY, csrf_matches, new_csrf_token

logger = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
FLASH_KEY = "flash"
SESSION_USER_KEY = "admin_user"


# ---------------------------------------------------------------------------
# Servis inti
# ---------------------------------------------------------------------------
def get_settings(request: Request) -> Settings:
    return request.app.state.settings


class AccountServiceMissing(Exception):
    """Mode multi-akun tetapi akun pada request tidak bisa disiapkan."""


async def _service_for_request(request: Request) -> UpCloudService:
    """Service milik akun aktif (multi-akun) atau service global (mode lama).

    Route memakai ini lewat dependency async `get_service`, sehingga pembuatan
    client per akun terjadi sekali lalu dipakai ulang oleh `AccountRegistry`.
    """
    active = getattr(request.state, "account", None)
    registry = getattr(request.app.state, "registry", None)
    if active is None or not active.multi or registry is None or active.snapshot is None:
        return request.app.state.service
    # `for_id` membaca/mendekripsi token dari SQLite (sinkron); jalankan di
    # thread agar tidak memblokir event loop, seperti pola DB lain di aplikasi.
    import asyncio

    runtime = await asyncio.to_thread(_runtime_for, registry, active.snapshot.id)
    if runtime is None:
        raise AccountServiceMissing(active.slug)
    return runtime.service


def _runtime_for(registry, account_id: int):
    """Wrapper sinkron: dipanggil di thread oleh `get_service`."""
    import asyncio as _asyncio

    return _asyncio.run(registry.for_id(account_id))


async def get_service(request: Request) -> UpCloudService:
    """Dependency async: jangan pakai `Depends(get_service)` di signature sinkron."""
    return await _service_for_request(request)


def get_eager_service(request: Request) -> UpCloudService:  # pragma: no cover - sinkron
    """Untuk kode yang butuh service tanpa `await` (mis. template filter)."""
    active = getattr(request.state, "account", None)
    registry = getattr(request.app.state, "registry", None)
    if active is None or not active.multi or registry is None or active.snapshot is None:
        return request.app.state.service
    runtime = registry.peek(active.snapshot.id)
    if runtime is None:
        raise AccountServiceMissing(active.slug)
    return runtime.service


def get_active_account(request: Request):
    return getattr(request.state, "account", None)


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_rate_limiter(request: Request):
    return request.app.state.login_limiter


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------
def ensure_csrf_token(request: Request) -> str:
    """Ambil token CSRF sesi; buat sekali bila belum ada."""
    token = request.session.get(CSRF_SESSION_KEY)
    if not token:
        token = new_csrf_token()
        request.session[CSRF_SESSION_KEY] = token
    return token


def resolve_client_ip(peer: str, forwarded_for: str) -> str:
    """Tentukan IP klien dari entri **paling kanan** `X-Forwarded-For`.

    Reverse proxy menambahkan IP asli di ujung kanan rantai, sedangkan bagian
    kiri sepenuhnya dikendalikan klien. Mengambil entri kiri (perilaku lama)
    membuat rate limit login bisa dilewati hanya dengan memutar nilai header:

        X-Forwarded-For: 10.9.9.1, 203.0.113.5   ->  ip = 10.9.9.1  (palsu)

    Dengan entri kanan, yang dipakai adalah alamat yang dicatat proxy sendiri.
    Karena itu proxy wajib **menimpa** header ini (`header_up X-Forwarded-For
    {remote_host}` di Caddy, `proxy_set_header ... $remote_addr` di Nginx),
    bukan menambahkannya (`$proxy_add_x_forwarded_for`).
    """
    parts = [part.strip() for part in forwarded_for.split(",") if part.strip()]
    if not parts:
        return peer
    candidate = parts[-1]
    # Tolak nilai yang bukan alamat IP agar tidak bisa dipakai mengacak kunci
    # rate limit dengan string sembarang.
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return peer
    return candidate


def _client_ip(request: Request, settings: Settings) -> str:
    peer = request.client.host if request.client else "unknown"
    if settings.trusted_proxy_headers:
        return resolve_client_ip(peer, request.headers.get("x-forwarded-for", ""))
    return peer


def get_client_ip(request: Request) -> str:
    return _client_ip(request, get_settings(request))


async def csrf_guard(request: Request) -> None:
    """Tolak request tulis tanpa token CSRF yang cocok (403)."""
    if request.method.upper() in SAFE_METHODS:
        return
    expected = request.session.get(CSRF_SESSION_KEY)
    submitted = request.headers.get(CSRF_HEADER)
    if not submitted:
        content_type = request.headers.get("content-type", "")
        if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            form = await request.form()
            value = form.get(CSRF_FORM_FIELD)
            submitted = value if isinstance(value, str) else None
    if not csrf_matches(expected, submitted):
        logger.warning("CSRF ditolak pada %s %s", request.method, request.url.path)
        raise ForbiddenError(
            "Sesi kedaluwarsa atau token keamanan tidak cocok.",
            detail="Muat ulang halaman, lalu ulangi aksi. Tidak ada perubahan yang dilakukan.",
        )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def current_user(request: Request) -> str | None:
    user = request.session.get(SESSION_USER_KEY)
    return user if isinstance(user, str) and user else None


def require_admin(request: Request) -> str:
    user = current_user(request)
    if user:
        return user
    raise LoginRequired(next_path=request.url.path + (f"?{request.url.query}" if request.url.query else ""))


class LoginRequired(Exception):
    """Sinyal redirect ke halaman login (ditangani exception handler)."""

    def __init__(self, next_path: str = "/") -> None:
        self.next_path = next_path


def get_actor(request: Request) -> Actor:
    user = current_user(request)
    if not user:
        raise LoginRequired(next_path=request.url.path)
    return Actor(kind="web", id=user, label=f"web:{user}")


# ---------------------------------------------------------------------------
# Flash message (satu kali tampil)
# ---------------------------------------------------------------------------
def add_flash(request: Request, message: str, *, level: str = "success") -> None:
    """Simpan pesan sekali tampil di sesi (tanpa data rahasia)."""
    if level not in {"success", "info", "warning", "danger"}:
        level = "info"
    items = list(request.session.get(FLASH_KEY) or [])
    items.append({"level": level, "message": message})
    request.session[FLASH_KEY] = items[-3:]


def pop_flashes(request: Request) -> list[dict[str, str]]:
    items = request.session.pop(FLASH_KEY, []) or []
    return [item for item in items if isinstance(item, dict) and item.get("message")]


def flash_redirect(url: str, request: Request, message: str, *, level: str = "success") -> RedirectResponse:
    add_flash(request, message, level=level)
    return RedirectResponse(url, status_code=303)


# ---------------------------------------------------------------------------
# Utilitas respons
# ---------------------------------------------------------------------------
def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


def wants_partial(request: Request) -> bool:
    return request.headers.get("hx-target") is not None


def no_store(response):
    """Cegah cache halaman yang memuat data akun."""
    response.headers["Cache-Control"] = "no-store"
    return response


def set_security_headers(response, *, settings: Settings):
    headers = MutableHeaders(scope=response.scope) if hasattr(response, "scope") else None  # pragma: no cover
    return headers


def security_headers(settings: Settings, *, is_https: bool) -> dict[str, str]:
    """Header keamanan dasar untuk semua respons HTML."""
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "same-origin",
        "Content-Security-Policy": (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "style-src 'self'; "
            "script-src 'self'; "
            "font-src 'self'; "
            "connect-src 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'none'"
        ),
    }
    if is_https:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


class PageContext(dict):
    """Konteks template: subclass dict agar bisa di-merge dengan `**`."""

    """Data yang selalu tersedia di template."""

    def __init__(self, **values: Any) -> None:
        super().__init__(**values)


def _versi_aset() -> str:
    from app import __version__

    return __version__()


def page_context(
    request: Request, *, active_nav: str, extra: dict[str, Any] | None = None
) -> PageContext:
    """Konteks dasar semua halaman, termasuk akun aktif dan tautan berprefiks."""
    from app.web.accounts import account_url, switch_account_url

    active = getattr(request.state, "account", None)
    registry = getattr(request.app.state, "registry", None)
    accounts: list[Any] = []
    if registry is not None and active is not None and active.multi:
        try:
            accounts = [
                {
                    "slug": item.slug,
                    "label": item.label,
                    "is_active": item.slug == active.slug,
                    "url": switch_account_url(request, active, item.slug),
                }
                for item in registry.store.list_snapshots(only_active=True)
            ]
        except Exception:  # pragma: no cover - DB belum siap
            accounts = []
    # Belum ada akun sama sekali (multi-akun aktif, DB kosong).
    #
    # Keadaan ini dulu hanya terlihat sebagai 303 berulang ke /accounts tanpa
    # penjelasan, sehingga menu terasa "tidak bisa diklik". Middleware sudah
    # mengalihkan ke /accounts; yang kurang adalah memberi tahu pengguna apa
    # yang harus dilakukan, dan menyembunyikan menu yang belum bisa dipakai.
    butuh_akun = bool(
        active is not None and active.multi and not active.slug
    ) or bool(
        getattr(request.state, "account_error", None)
        and "tidak ada akun" in str(request.state.account_error)
    )
    return PageContext(
        settings=get_settings(request),
        active_nav=active_nav,
        # Cache buster: URL aset ikut versi aplikasi, sehingga setelah upgrade
        # browser tidak memakai CSS/JS lama (penyebab tampilan "setengah jadi"):
        # /static/css/app.css?v=1.2.0
        asset_version=_versi_aset(),
        butuh_akun=butuh_akun,
        csrf_token=ensure_csrf_token(request),
        flashes=pop_flashes(request),
        admin_user=current_user(request),
        dry_run=active.dry_run if active is not None else request.app.state.service.is_dry_run(),
        account=active,
        accounts=accounts,
        account_prefix=f"/a/{active.slug}" if active is not None and active.multi else "",
        url_for=lambda path: account_url(request, path),
        multi_account=bool(active is not None and active.multi),
        # Menu Akun hanya berguna bila multi-akun benar-benar aktif: menambah
        # akun di mode tunggal tidak mengubah apa pun.
        registry_ready=bool(
            registry is not None and getattr(get_settings(request), "multi_account_enabled", False)
        ),
        **(extra or {}),
    )


__all__ = [
    "Depends",
    "LoginRequired",
    "add_flash",
    "csrf_guard",
    "current_user",
    "ensure_csrf_token",
    "flash_redirect",
    "get_actor",
    "get_client_ip",
    "get_db",
    "get_rate_limiter",
    "get_service",
    "get_settings",
    "is_htmx",
    "page_context",
    "require_admin",
    "security_headers",
]
