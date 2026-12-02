"""Halaman akun UpCloud: daftar, tambah, ubah, uji token, aktif/nonaktif, hapus.

Token **tidak pernah** dikirim balik ke browser: formulir hanya menerima token
baru (kosong = token lama dipertahankan), dan yang ditampilkan hanya hint
(`ucat_…1234`) plus status verifikasi terakhir.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from app.core.errors import AppError, ValidationError
from app.db import repository as repo
from app.db.models import DEFAULT_ACCOUNT_ID, UpCloudAccount
from app.upcloud.accounts import AccountError, AccountRegistry, AccountStore
from app.web.accounts import AccountNotFound, require_account
from app.web.deps import add_flash, get_actor, get_db, page_context

logger = logging.getLogger(__name__)
router = APIRouter()


# --------------------------------------------------------------------------- bantuan
def _registry(request: Request) -> AccountRegistry:
    registry = getattr(request.app.state, "registry", None)
    if registry is None:
        raise AccountError(
            "Multi-akun belum aktif: isi ACCOUNTS_ENCRYPTION_KEY lalu jalankan migrasi.",
            code="multi_account_off",
            http_status=409,
        )
    return registry


def _store(request: Request) -> AccountStore:
    return _registry(request).store


def _parse_optional_int(raw: str, field: str) -> int | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as error:
        raise ValidationError("Nilai harus berupa angka bulat.", field=field) from error


def _parse_optional_float(raw: str, field: str) -> float | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError as error:
        raise ValidationError("Nilai harus berupa angka.", field=field) from error


def _render(
    request: Request,
    *,
    status_code: int = 200,
    form: dict | None = None,
    errors: dict[str, str] | None = None,
) -> Response:
    registry = getattr(request.app.state, "registry", None)
    # Tanpa kunci enkripsi registry tidak ada: halaman tetap dirender agar
    # pengguna tahu apa yang harus diisi, bukan halaman galat.
    accounts = registry.store.list_snapshots() if registry is not None else []
    context = page_context(request, active_nav="accounts")
    multi_on = bool(getattr(request.app.state.settings, "multi_account_enabled", False))
    context.update(
        {
            # Tanpa MULTI_ACCOUNT_ENABLED, akun di database tidak dipakai untuk
            # merutekan halaman: tampilkan penjelasan, bukan form yang sia-sia.
            "account_rows": accounts if multi_on else [],
            "form": form or {},
            "errors": errors or {},
            "multi_account": True,
            "multi_account_disabled": not multi_on,
        }
    )
    return request.app.state.templates.TemplateResponse(
        request, "pages/accounts.html", context, status_code=status_code
    )


def _log(db, actor, message: str, account_id: int | None = None) -> None:
    try:
        with db.begin() as session:
            repo.add_log(
                session,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action="update_settings",
                status="ok",
                target_type="account",
                target_id="accounts",
                target_label="Akun UpCloud",
                message=message,
                dry_run=True,
                # Halaman akun bersifat global; catat di akun bawaan bila ada.
                account_id=account_id or _default_account_id(db),
            )
            session.commit()
    except Exception:  # pragma: no cover - log tidak boleh menggagalkan aksi
        logger.exception("gagal menulis log akun")


async def _render_invalid(
    request: Request, *, form: dict, field: str, message: str
) -> Response:
    """Render ulang formulir dengan satu pesan galat (di luar blok `except`)."""
    errors = {field: message}
    return await asyncio.to_thread(
        lambda: _render(request, status_code=422, form=form, errors=errors)
    )


def _default_account_id(db) -> int:
    """Akun pertama (id terkecil) untuk mencatat log halaman global."""
    try:
        with db.begin() as session:
            first = session.scalars(select(UpCloudAccount.id).order_by(UpCloudAccount.id)).first()
        return int(first) if first is not None else DEFAULT_ACCOUNT_ID
    except Exception:  # pragma: no cover - DB belum siap
        return DEFAULT_ACCOUNT_ID


# --------------------------------------------------------------------------- daftar
@router.get("/accounts", response_class=HTMLResponse)
async def accounts_list(request: Request) -> Response:
    await _bootstrap(request)
    return await asyncio.to_thread(lambda: _render(request))


# --------------------------------------------------------------------------- tambah
async def _bootstrap(request: Request) -> None:
    """Halaman akun harus tetap bisa dibuka walau belum ada akun sama sekali.

    Instalasi baru (mode multi-akun, DB kosong) harus bisa menambah akun
    pertama lewat web; karena itu ketiadaan akun bukan alasan menolak request.
    """
    try:
        await require_account(request)
    except AccountNotFound:
        # Tidak ada akun di DB: halaman tetap dirender (form tambah akun).
        return


async def _fields(request: Request) -> dict[str, str]:
    """Ambil form mentah sebagai string.

    Checkbox yang tidak dicentang tidak dikirim browser, dan nilai kosong akan
    jatuh ke default parameter `Form(...)` bila memakai anotasi — karena itu
    semua nilai dibaca langsung dari `request.form()`.
    """
    raw = await request.form()
    return {key: str(value) for key, value in raw.items() if isinstance(value, str)}


@router.post("/accounts", response_class=HTMLResponse)
async def account_create(request: Request) -> Response:
    await _bootstrap(request)
    try:
        store = _store(request)
    except AccountError:
        # Instalasi baru: registry belum dibangun karena belum ada kunci/akun.
        add_flash(
            request,
            "Multi-akun belum aktif. Isi ACCOUNTS_ENCRYPTION_KEY lalu jalankan ulang aplikasi.",
            level="danger",
        )
        return RedirectResponse("/accounts", status_code=303)
    raw = await _fields(request)
    slug = raw.get("slug", "")
    label = raw.get("label", "")
    token = raw.get("token", "")
    is_default = raw.get("is_default") == "on"
    is_active = raw.get("is_active") == "on"
    max_servers = raw.get("max_servers", "")
    min_credits_required = raw.get("min_credits_required", "")
    max_monthly_cost = raw.get("max_monthly_cost", "")
    form = {
        "slug": slug,
        "label": label,
        "is_default": "on" if is_default else "",
        "max_servers": max_servers,
        "min_credits_required": min_credits_required,
        "max_monthly_cost": max_monthly_cost,
    }
    if not token.strip():
        return await _render_invalid(
            request, form=form, field="token", message="Token API wajib diisi."
        )
    try:
        created = await asyncio.to_thread(
            store.create,
            slug=slug,
            label=label,
            token=token.strip(),
            is_active=is_active,
            is_default=is_default,
            dry_run=True,
            max_servers=_parse_optional_int(max_servers, "max_servers"),
            min_credits_required=_parse_optional_float(min_credits_required, "min_credits_required"),
            max_monthly_cost=_parse_optional_float(max_monthly_cost, "max_monthly_cost"),
        )
    except ValidationError as error:
        return await _render_invalid(
            request, form=form, field=error.field or "slug", message=error.message
        )
    except AccountError as error:
        return await _render_invalid(request, form=form, field="slug", message=error.message)

    await asyncio.to_thread(
        _log,
        get_db(request),
        get_actor(request),
        f"Akun “{created.label}” ditambahkan (slug {created.slug}).",
    )
    add_flash(request, f"Akun “{created.label}” ditambahkan.", level="success")
    return RedirectResponse("/accounts", status_code=303)


# --------------------------------------------------------------------------- ubah
@router.post("/accounts/{account_id}", response_class=HTMLResponse)
async def account_update(request: Request, account_id: int) -> Response:
    await _bootstrap(request)
    store = _store(request)
    raw = await _fields(request)
    label = raw.get("label", "")
    token = raw.get("token", "")
    is_default = raw.get("is_default") == "on"
    is_active = raw.get("is_active") == "on"
    max_servers = raw.get("max_servers", "")
    min_credits_required = raw.get("min_credits_required", "")
    max_monthly_cost = raw.get("max_monthly_cost", "")
    try:
        updated = await asyncio.to_thread(
            store.update,
            account_id,
            label=label,
            token=token.strip() or None,
            is_active=is_active,
            is_default=is_default,
            max_servers=_parse_optional_int(max_servers, "max_servers"),
            min_credits_required=_parse_optional_float(min_credits_required, "min_credits_required"),
            max_monthly_cost=_parse_optional_float(max_monthly_cost, "max_monthly_cost"),
        )
    except ValidationError as error:
        return await _render_invalid(
            request, form={"label": label}, field=error.field or "label", message=error.message
        )
    except AccountError as error:
        add_flash(request, error.message, level="danger")
        return RedirectResponse("/accounts", status_code=303)

    # Token/setelan bisa berubah: runtime lama dibuang agar nilai baru dipakai.
    _registry(request).invalidate(account_id)
    await asyncio.to_thread(
        _log,
        get_db(request),
        get_actor(request),
        f"Akun “{updated.label}” diperbarui (slug {updated.slug}).",
    )
    add_flash(request, f"Akun “{updated.label}” diperbarui.", level="success")
    return RedirectResponse("/accounts", status_code=303)


# --------------------------------------------------------------------------- uji token
@router.post("/accounts/{account_id}/check", response_class=HTMLResponse)
async def account_check(request: Request, account_id: int) -> Response:
    await _bootstrap(request)
    registry = _registry(request)
    store = registry.store
    snapshot = await asyncio.to_thread(store.get, account_id)
    if snapshot is None:
        add_flash(request, "Akun tidak ditemukan.", level="warning")
        return RedirectResponse("/accounts", status_code=303)

    ok, message, username = True, "Token diterima UpCloud.", ""
    try:
        # Runtime registry sudah memakai client palsu pada tes.
        runtime = await registry.for_account(snapshot)
        account = await runtime.service.get_account()
        username = account.username or ""
        if username:
            message = f"Token diterima UpCloud sebagai {username}."
    except AppError as error:
        ok, message = False, error.message
    except Exception as error:  # pragma: no cover - jaringan tak terduga
        ok, message = False, f"Gagal memeriksa token: {error.__class__.__name__}"

    await asyncio.to_thread(store.record_check, account_id, ok=ok, message=message, username=username)
    add_flash(request, message, level="success" if ok else "danger")
    return RedirectResponse("/accounts", status_code=303)


# --------------------------------------------------------------------------- hapus
@router.post("/accounts/{account_id}/delete", response_class=HTMLResponse)
async def account_delete(request: Request, account_id: int) -> Response:
    await _bootstrap(request)
    registry = _registry(request)
    # `?paksa=1` dari formulir "hapus walau ada VPS" (setelah pengguna
    # mengonfirmasi bahwa VPS-nya sudah dihapus manual di hub UpCloud).
    paksa = request.query_params.get("paksa") in {"1", "true", "ya"}
    try:
        await asyncio.to_thread(registry.store.delete, account_id, force=paksa)
    except AccountError as error:
        add_flash(request, error.message, level="danger")
        return RedirectResponse("/accounts", status_code=303)
    registry.invalidate(account_id)
    await asyncio.to_thread(
        _log, get_db(request), get_actor(request), f"Akun #{account_id} dihapus."
    )
    add_flash(request, "Akun dihapus. VPS yang sudah ada tetap di UpCloud.", level="info")
    return RedirectResponse("/accounts", status_code=303)
