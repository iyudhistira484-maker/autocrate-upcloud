"""Login/logout: rate limit, rotasi sesi, dan pesan galat generik."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.web.deps import (
    SESSION_USER_KEY,
    add_flash,
    csrf_guard,
    current_user,
    ensure_csrf_token,
    get_client_ip,
    get_rate_limiter,
    get_settings,
    pop_flashes,
)
from app.web.security import verify_password

logger = logging.getLogger(__name__)
router = APIRouter()


def _safe_next(target: str | None) -> str:
    """Hanya izinkan path internal (cegah open redirect)."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return "/"
    if target.startswith("/login") or target.startswith("/logout"):
        return "/"
    return target


def _render_login(
    request: Request,
    *,
    error: str = "",
    status_code: int = 200,
    username: str = "",
    locked_seconds: int = 0,
    attempts_left: int | None = None,
) -> Response:
    settings = get_settings(request)
    templates = request.app.state.templates
    context = {
        "request": request,
        "settings": settings,
        "csrf_token": ensure_csrf_token(request),
        "error": error,
        "username": username,
        "locked_seconds": locked_seconds,
        "attempts_left": attempts_left,
        "flashes": pop_flashes(request),
        "next_path": _safe_next(request.query_params.get("next")),
        "dry_run": request.app.state.service.is_dry_run(),
    }
    return templates.TemplateResponse(request, "pages/login.html", context, status_code=status_code)


@router.get("/login", response_class=HTMLResponse)
async def login_form(request: Request) -> Response:
    if current_user(request):
        return RedirectResponse(_safe_next(request.query_params.get("next")), status_code=303)
    return _render_login(request)


@router.post("/login", response_class=HTMLResponse, dependencies=[Depends(csrf_guard)])
async def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next_path: str = Form("/"),
) -> Response:
    settings = get_settings(request)
    limiter = get_rate_limiter(request)
    ip = get_client_ip(request)
    clean_user = username.strip()

    blocked, seconds_left = limiter.is_blocked(ip, clean_user)
    if blocked:
        logger.warning("login diblokir sementara untuk ip=%s", ip)
        return _render_login(
            request,
            error=f"Terlalu banyak percobaan. Coba lagi dalam {seconds_left} detik.",
            status_code=429,
            username=clean_user,
            locked_seconds=seconds_left,
        )

    password_hash = settings.admin_password_hash.get_secret_value()
    configured = bool(password_hash and settings.admin_username)
    valid = (
        verify_password(password_hash, password)
        and clean_user == settings.admin_username
        and bool(password)
    )

    if not valid:
        limiter.record_failure(ip, clean_user)
        left = limiter.attempts_left(ip, clean_user)
        message = "Username atau password salah."
        if not configured:
            message = "Admin belum dikonfigurasi: isi ADMIN_PASSWORD_HASH di .env."
        logger.info("login gagal ip=%s sisa=%s", ip, left)
        return _render_login(
            request,
            error=message,
            status_code=401,
            username=clean_user,
            attempts_left=left,
        )

    # Rotasi sesi: buang seluruh isi sesi lama (cegah session fixation), lalu
    # buat token CSRF baru.
    request.session.clear()
    request.session[SESSION_USER_KEY] = settings.admin_username
    ensure_csrf_token(request)
    limiter.reset(ip, clean_user)
    logger.info("login berhasil user=%s", settings.admin_username)
    add_flash(request, "Berhasil masuk.")
    return RedirectResponse(_safe_next(next_path), status_code=303)


@router.post("/logout", dependencies=[Depends(csrf_guard)])
async def logout(request: Request) -> Response:
    request.session.clear()
    response = RedirectResponse("/login", status_code=303)
    # Token sesi lama tidak berlaku lagi; hapus cookie di klien juga.
    response.delete_cookie(get_settings(request).session_cookie_name)
    return response


__all__ = ["router"]
