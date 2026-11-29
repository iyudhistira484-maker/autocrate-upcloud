"""Perakitan aplikasi FastAPI dashboard.

Urutan middleware penting:

1. `SessionMiddleware` (menandatangani cookie sesi),
2. `TrustedHostMiddleware` (menolak Host header asing),
3. `SecurityHeadersMiddleware` (CSP, nosniff, frame deny).

Auth & CSRF dipasang per-router (lihat `app/web/routes/__init__.py`), bukan
middleware, agar route publik (`/login`, `/static`) tetap bisa diakses.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.base import create_session_factory, engine_from_settings, init_db
from app.db.session import Database
from app.upcloud.client import UpCloudClient
from app.upcloud.service import UpCloudService
from app.web import pipeline
from app.web.deps import LoginRequired, current_user, security_headers
from app.web.routes import auth, logs, presets, servers, settings as settings_routes
from app.web.security import LoginRateLimiter
from app.web.templating import build_templates

logger = logging.getLogger(__name__)

APP_VERSION = "5"
STATIC_DIR = Path(__file__).parent / "static"


class SecurityHeadersMiddleware:
    """Tambahkan header keamanan ke setiap respons HTTP."""

    def __init__(self, app, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = security_headers(self.settings, is_https=self.settings.is_https)
                existing = {key.lower() for key, _ in message.get("headers", [])}
                raw = list(message.get("headers", []))
                for key, value in headers.items():
                    if key.lower() not in existing:
                        raw.append((key.lower().encode(), value.encode()))
                message["headers"] = raw
            await send(message)

        await self.app(scope, receive, send_wrapper)


def build_web_app(
    settings: Settings | None = None,
    *,
    service: UpCloudService | None = None,
    db: Database | None = None,
    client: UpCloudClient | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    templates = build_templates()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = None
        created_client = None
        # DB/service yang disuntikkan (test) tidak boleh diganti di lifespan.
        if app.state.engine is None and app.state.db is None:
            engine = engine_from_settings(app.state.settings)
            init_db(engine)
            app.state.engine = engine
            app.state.db = Database(create_session_factory(engine))
        if app.state.client is None and app.state.service is None:
            created_client = UpCloudClient(app.state.settings)
            app.state.client = created_client
            app.state.service = UpCloudService(app.state.settings, created_client)
        logger.info(
            "dashboard siap (DRY_RUN=%s, versi skema=%s)",
            app.state.service.is_dry_run(),
            APP_VERSION,
        )
        try:
            yield
        finally:
            if created_client is not None:
                await created_client.aclose()
            if engine is not None:
                engine.dispose()

    app = FastAPI(
        title="autocrate-upcloud",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.templates = templates
    app.state.engine = None
    app.state.service = service
    app.state.client = client
    app.state.db = db
    app.state.flows = pipeline.WebFlowStore()
    app.state.login_limiter = LoginRateLimiter(
        max_attempts=settings.login_rate_limit_attempts,
        window_seconds=settings.login_rate_limit_window_seconds,
    )

    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
    # `ALLOWED_HOSTS=*` hanya untuk pengembangan lokal di balik proxy preview.
    # Di produksi, isi host eksplisit agar Host header injection tertolak.
    hosts = settings.allowed_host_list or ["localhost"]
    if "*" not in hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret.get_secret_value() or "ubah-session-secret",
        session_cookie=settings.session_cookie_name,
        max_age=settings.session_max_age_seconds,
        same_site="lax",
        https_only=settings.cookie_secure,
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Route publik.
    app.include_router(auth.router)

    # Route terlindungi: auth + CSRF di level router.
    from fastapi import Depends

    from app.web.deps import csrf_guard, require_admin

    protected = [Depends(require_admin), Depends(csrf_guard)]
    app.include_router(servers.router, dependencies=protected)
    app.include_router(presets.router, dependencies=protected)
    app.include_router(logs.router, dependencies=protected)
    app.include_router(settings_routes.router, dependencies=protected)

    # --- Exception handler ---------------------------------------------------
    def render_error(
        request: Request, status_code: int, title: str, message: str, *, detail: str = ""
    ) -> HTMLResponse:
        context = {
            "request": request,
            "status_code": status_code,
            "title": title,
            "message": message,
            "detail": detail,
        }
        return templates.TemplateResponse(
            request, "pages/error.html", context, status_code=status_code
        )

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired) -> RedirectResponse:
        from urllib.parse import quote

        return RedirectResponse(f"/login?next={quote(exc.next_path)}", status_code=303)

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> HTMLResponse | JSONResponse:
        status_code = getattr(exc, "http_status", 400) or 400
        if status_code == 401:
            status_code = 403
        message = exc.message
        detail = exc.detail or ""
        title = {
            403: "Akses ditolak",
            404: "Tidak ditemukan",
            422: "Isian tidak valid",
        }.get(status_code, "Aksi tidak bisa diselesaikan")
        logger.warning("AppError %s pada %s: %s", exc.code, request.url.path, message)
        return render_error(request, status_code, title, message, detail=detail)

    @app.exception_handler(404)
    async def _not_found(request: Request, exc) -> HTMLResponse:  # noqa: ANN001
        return render_error(
            request,
            404,
            "Halaman tidak ditemukan",
            "Alamat yang dibuka tidak ada. Periksa tautan atau kembali ke daftar VPS.",
        )

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok", "dry_run": app.state.service is not None and app.state.service.is_dry_run()})

    @app.middleware("http")
    async def cache_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
        else:
            response.headers["Cache-Control"] = "no-store"
        return response

    # Konteks tambahan untuk halaman yang butuh status login.
    @app.middleware("http")
    async def attach_user(request: Request, call_next):
        request.state.current_user = None
        try:
            request.state.current_user = current_user(request)
        except Exception:  # pragma: no cover - sesi rusak ditangani SessionMiddleware
            request.state.current_user = None
        return await call_next(request)

    return app


def create_app() -> FastAPI:  # pragma: no cover - dipakai uvicorn
    """Factory untuk `uvicorn app.web.app:create_app --factory`."""
    from app.core.logging import setup_logging

    settings = get_settings()
    setup_logging(settings.log_level, settings.secrets_for_redaction())
    for problem in settings.startup_problems():
        logger.warning("konfigurasi: %s", problem)
    return build_web_app(settings)


def main() -> None:  # pragma: no cover - pintu masuk `python -m app.web.app`
    """Jalankan dashboard dengan uvicorn (satu worker, lihat docs/STAGE-5.md)."""
    import uvicorn

    uvicorn.run(
        "app.web.app:create_app",
        factory=True,
        host="0.0.0.0",
        port=8000,
        log_level="info",
        workers=1,
    )


if __name__ == "__main__":  # pragma: no cover
    main()
