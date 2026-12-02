"""Konteks akun untuk dashboard: akun aktif per request dan cara menyediakan
`UpCloudService` milik akun itu.

Dua mode:

- **legacy** (`MULTI_ACCOUNT_ENABLED=false`): perilaku lama, satu service dari
  `.env`. Akun default di DB (bila ada) hanya dipakai untuk menampilkan nama.
- **multi-akun** (`true`): akun ditentukan dari URL `/a/{slug}/…`, lalu service
  dibuat/diambil dari `AccountRegistry` di `app.state.registry`.

Aturan yang dipegang:

- Akun **tidak pernah** diambil dari cookie saja. Slug ada di URL setiap form,
  supaya dua tab untuk dua akun tidak saling menimpa.
- Setiap request yang menyangkut data akun memanggil `require_account()`; bila
  akun tidak ada/nonaktif hasilnya halaman 404 rapi, bukan data akun lain.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from starlette.datastructures import URL

from app.upcloud.accounts import AccountSnapshot


class AccountNotFound(Exception):
    """Akun pada URL tidak ada / nonaktif."""

    def __init__(self, slug: str) -> None:
        super().__init__(f"Akun '{slug}' tidak ditemukan atau sedang nonaktif.")
        self.slug = slug
        # Slug khusus penanda "multi-akun aktif tetapi tabel akun masih kosong".
        self.tidak_ada_akun = slug == "(tidak ada akun)"


class AccountRequired(Exception):
    """Mode multi-akun tetapi request tidak menyebut akun."""


@dataclass(frozen=True)
class ActiveAccount:
    """Akun yang sedang dipakai pada request ini."""

    snapshot: AccountSnapshot | None
    slug: str
    label: str
    dry_run: bool
    multi: bool

    @property
    def is_real(self) -> bool:
        return self.snapshot is not None


def account_prefix(request: Request) -> str:
    """Awalan URL untuk akun aktif (`/a/produksi`) atau string kosong."""
    active = getattr(request.state, "account", None)
    if active is None or not active.multi:
        return ""
    return f"/a/{active.slug}"


def redirect_to(request: Request, path: str, *, status_code: int = 303):
    """`RedirectResponse` ke path di akun aktif (anti “keluar dari akun”).

    Route yang mengalihkan ke halaman lain wajib memakai ini, bukan
    `RedirectResponse("/servers/...")`, karena URL tanpa prefiks akan jatuh ke
    akun bawaan — pengguna yang sedang di akun B tiba-tiba melihat akun A.
    """
    from fastapi.responses import RedirectResponse

    return RedirectResponse(account_url(request, path), status_code=status_code)


def account_url(request: Request, path: str) -> str:
    """Bangun URL yang mempertahankan akun aktif.

    Dipakai template (`account_url('/servers/new')`) agar tidak ada tautan yang
    diam-diam berpindah akun.
    """
    path = "/" + path.lstrip("/") if path else ""
    prefix = account_prefix(request)
    if not prefix:
        return path or "/"
    if not path or path == "/":
        return prefix
    return f"{prefix}{path}"


def _candidate_slugs(request: Request) -> list[str]:
    """Slug akun yang disebut URL (`/a/{slug}/…`); kosong bila tidak ada."""
    urls = [request.url.path]
    try:  # URL asli dari reverse proxy (mis. `next`)
        urls.append(str(request.url))
    except Exception:  # pragma: no cover - URL selalu ada
        pass
    candidates: list[str] = []
    for raw in urls:
        url = URL(raw)
        segments = [part for part in url.path.split("/") if part]
        if len(segments) >= 2 and segments[0] == "a":
            candidates.append(segments[1])
    # Akun **tidak** pernah diambil dari cookie/sesi: URL setiap halaman sudah
    # menyebut akunnya, sehingga dua tab untuk dua akun tidak saling menimpa.
    return candidates


async def resolve_account(request: Request) -> ActiveAccount:
    """Tentukan akun untuk request ini (tanpa menyentuh layanan UpCloud)."""
    settings = request.app.state.settings
    multi = bool(getattr(settings, "multi_account_enabled", False))
    snapshot: AccountSnapshot | None = None

    if multi:
        registry = request.app.state.registry
        requested = _path_slug(request)
        for slug in _candidate_slugs(request):
            found = registry.store.get_by_slug(slug)
            if found is not None and found.is_active:
                snapshot = found
                break
        if snapshot is None and requested:
            # Slug eksplisit di URL tetapi tidak ada/nonaktif: jangan diam-diam
            # memakai akun default — aksi destruktif bisa kena akun yang salah.
            raise AccountNotFound(requested)
        if snapshot is None:
            # Mode multi tanpa slug yang sah: pakai akun default agar pengguna
            # tidak terjebak, tetapi URL kanonik tetap akun (lihat next_url).
            default = registry.store.default()
            if default is not None:
                snapshot = default
            else:
                raise AccountNotFound("(tidak ada akun)")
    else:
        registry = getattr(request.app.state, "registry", None)
        if registry is not None:
            try:
                snapshot = registry.store.default()
            except Exception:  # pragma: no cover - tabel belum ada
                snapshot = None

    active = ActiveAccount(
        snapshot=snapshot,
        slug=snapshot.slug if snapshot else "",
        label=snapshot.label if snapshot else "Akun utama",
        dry_run=_effective_dry_run(request, snapshot),
        multi=multi,
    )
    request.state.account = active
    return active


def _path_slug(request: Request) -> str:
    """Slug dari `/a/{slug}/…` pada URL, atau string kosong."""
    segments = [part for part in request.url.path.split("/") if part]
    if len(segments) >= 2 and segments[0] == "a":
        return segments[1]
    return ""


def _effective_dry_run(request: Request, snapshot: AccountSnapshot | None) -> bool:
    """DRY_RUN efektif: pengaman global selalu menang."""
    settings = request.app.state.settings
    if snapshot is None:
        service = getattr(request.app.state, "service", None)
        return bool(service.is_dry_run()) if service is not None else bool(settings.dry_run)
    return bool(settings.dry_run or snapshot.dry_run)


async def require_account(request: Request) -> ActiveAccount:
    """Ambil akun aktif; 404 rapi bila mode multi-akun tetapi tidak ada akun sah."""
    active = getattr(request.state, "account", None)
    if active is None:
        active = await resolve_account(request)
    return active


def canonical_url(request: Request, active: ActiveAccount) -> str | None:
    """URL kanonik bila request multi-akun belum memakai slug (`/` -> `/a/slug`)."""
    if not active.multi or not active.slug:
        return None
    segments = [part for part in request.url.path.split("/") if part]
    if segments and segments[0] == "a":
        return None
    suffix = request.url.path if request.url.path != "/" else ""
    url = f"/a/{active.slug}{suffix}"
    if request.url.query:
        url += f"?{request.url.query}"
    return url


def switch_account_url(request: Request, active: ActiveAccount, slug: str) -> str:
    """URL untuk berpindah akun, mempertahankan halaman yang sedang dibuka."""
    segments = [part for part in request.url.path.split("/") if part]
    rest = segments[2:] if len(segments) >= 2 and segments[0] == "a" else segments
    # Halaman detail berbasis id/job tidak aman dipindah ke akun lain.
    if rest and rest[0] in {"servers", "presets", "logs"} and any(
        part not in {"servers", "presets", "logs", "new", "jobs"} and not part.isdigit() for part in rest[1:2]
    ):
        rest = [rest[0]]
    url = "/a/" + slug + ("/" + "/".join(rest) if rest else "")
    return url


__all__ = [
    "AccountNotFound",
    "AccountRequired",
    "ActiveAccount",
    "account_prefix",
    "account_url",
    "canonical_url",
    "require_account",
    "resolve_account",
    "switch_account_url",
]
