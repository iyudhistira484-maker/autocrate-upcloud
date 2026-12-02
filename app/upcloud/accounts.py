"""Akun UpCloud jamak: baca/tulis baris akun, dan registry service per akun.

Dua hal yang wajib benar dan mudah salah:

1. **Isolasi**: setiap akun punya `UpCloudService` sendiri, karena `TTLCache`
   (zona/plan/template/harga) dan `DryRunState` hidup di dalam service. Berbagi
   satu service antar akun akan menampilkan harga/plan akun lain.
2. **Rahasia**: token hanya didekripsi saat membuat client, tidak pernah
   disimpan di objek yang dirender ke HTML dan tidak pernah masuk log.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.config import Settings
from app.core.crypto import TokenCipher, TokenCipherError, mask_token, token_hint
from app.core.errors import AppError
from app.db.models import CreatedServer, UpCloudAccount
from app.db.session import Database
from app.upcloud.client import UpCloudClient
from app.upcloud.service import UpCloudService

logger = logging.getLogger(__name__)

SLUG_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$")

# Slug yang tidak boleh dipakai karena bentrok dengan rute aplikasi.
RESERVED_SLUGS = frozenset(
    {
        "a", "accounts", "akun", "login", "logout", "static", "servers", "presets",
        "logs", "settings", "healthz", "readyz", "tg", "api", "admin", "new",
    }
)


class AccountError(AppError):
    """Kesalahan yang bisa ditampilkan ke pengguna (tanpa nilai rahasia).

    `AppError` memakai atribut kelas untuk `code`/`http_status`, jadi nilai
    per-instans harus diset setelah `super().__init__`.
    """

    code = "ACCOUNT_ERROR"
    http_status = 400

    def __init__(
        self, message: str, *, code: str | None = None, http_status: int | None = None
    ) -> None:
        super().__init__(message)
        if code:
            self.code = code
        if http_status:
            self.http_status = http_status


def validate_slug(slug: str) -> str:
    """Slug dipakai di URL: huruf kecil, angka, tanda hubung."""
    slug = (slug or "").strip().lower()
    if not slug:
        raise AccountError("Slug akun wajib diisi (mis. produksi, lab, klien-a).")
    if not SLUG_PATTERN.match(slug):
        raise AccountError(
            "Slug hanya boleh huruf kecil, angka, dan tanda hubung (2–32 karakter, "
            "tidak diawali/diakhiri tanda hubung)."
        )
    if slug in RESERVED_SLUGS:
        raise AccountError(f"Slug '{slug}' dipakai aplikasi. Pilih nama lain.")
    return slug


@dataclass(frozen=True)
class AccountSettings:
    """Nilai efektif per akun: batas akun bila diisi, selain itu nilai global."""

    dry_run: bool
    max_servers: int
    min_credits_required: float
    max_monthly_cost: float

    @classmethod
    def resolve(cls, account: AccountSnapshot, base: Settings) -> "AccountSettings":
        """Gabungkan setelan akun dengan setelan global.

        Aturan keamanan: `DRY_RUN=true` global **selalu** menang. Akun tidak
        boleh memaksa aksi nyata bila pengaman global sedang menyala.
        """
        return cls(
            dry_run=bool(base.dry_run or account.dry_run),
            max_servers=account.max_servers if account.max_servers is not None else base.max_servers,
            min_credits_required=(
                account.min_credits_required
                if account.min_credits_required is not None
                else base.min_credits_required
            ),
            max_monthly_cost=(
                account.max_monthly_cost
                if account.max_monthly_cost is not None
                else base.max_monthly_cost
            ),
        )


@dataclass(frozen=True)
class AccountSnapshot:
    """Data akun yang aman dirender (tanpa token)."""

    id: int
    slug: str
    label: str
    username: str
    token_hint: str
    is_active: bool
    is_default: bool
    dry_run: bool
    max_servers: int | None
    min_credits_required: float | None
    max_monthly_cost: float | None
    has_token: bool
    last_check_ok: bool | None = None
    last_check_message: str = ""
    last_checked_at: datetime | None = None

    @classmethod
    def from_row(cls, row: UpCloudAccount) -> "AccountSnapshot":
        return cls(
            id=int(row.id),
            slug=str(row.slug),
            label=str(row.label),
            username=str(row.username or ""),
            token_hint=str(row.token_hint or ""),
            is_active=bool(row.is_active),
            is_default=bool(row.is_default),
            dry_run=bool(row.dry_run),
            max_servers=row.max_servers,
            min_credits_required=row.min_credits_required,
            max_monthly_cost=row.max_monthly_cost,
            has_token=bool(row.token_encrypted),
            last_check_ok=None if row.last_check_ok is None else bool(row.last_check_ok),
            last_check_message=str(row.last_check_message or ""),
            last_checked_at=row.last_checked_at,
        )


# ---------------------------------------------------------------------------
# Penyimpanan akun (DB)
# ---------------------------------------------------------------------------
class AccountStore:
    """Baca/tulis akun. Token hanya keluar lewat `token_for()`."""

    def __init__(self, db: Database, cipher: TokenCipher) -> None:
        self._db = db
        self._cipher = cipher

    # ---------------------------------------------------------------- baca
    def list_snapshots(self, *, only_active: bool = False) -> list[AccountSnapshot]:
        with self._db.begin() as session:
            query = select(UpCloudAccount).order_by(UpCloudAccount.id)
            if only_active:
                query = query.where(UpCloudAccount.is_active.is_(True))
            return [AccountSnapshot.from_row(row) for row in session.scalars(query)]

    def list_snapshots_async(self, *, only_active: bool = False) -> list[AccountSnapshot]:
        """Versi untuk dipakai di route async (SQLite cepat, tapi tetap di thread)."""
        return self.list_snapshots(only_active=only_active)

    def get(self, account_id: int) -> AccountSnapshot | None:
        with self._db.begin() as session:
            row = session.get(UpCloudAccount, account_id)
            return AccountSnapshot.from_row(row) if row is not None else None

    def get_by_slug(self, slug: str) -> AccountSnapshot | None:
        with self._db.begin() as session:
            row = session.scalars(
                select(UpCloudAccount).where(UpCloudAccount.slug == slug)
            ).first()
            return AccountSnapshot.from_row(row) if row is not None else None

    def default(self) -> AccountSnapshot | None:
        with self._db.begin() as session:
            row = session.scalars(
                select(UpCloudAccount)
                .where(UpCloudAccount.is_active.is_(True))
                .order_by(UpCloudAccount.is_default.desc(), UpCloudAccount.id)
            ).first()
            return AccountSnapshot.from_row(row) if row is not None else None

    def token_for(self, account_id: int) -> str:
        """Dekripsi token akun. Satu-satunya jalur untuk mendapatkan token."""
        with self._db.begin() as session:
            row = session.get(UpCloudAccount, account_id)
            if row is None:
                raise AccountError("Akun tidak ditemukan.", code="account_missing", http_status=404)
            try:
                return self._cipher.decrypt(row.token_encrypted)
            except TokenCipherError as error:
                raise AccountError(str(error), code="account_key_mismatch", http_status=409) from error

    # --------------------------------------------------------------- tulis
    def create(
        self,
        *,
        slug: str,
        label: str,
        token: str,
        is_active: bool = True,
        is_default: bool = False,
        dry_run: bool = True,
        max_servers: int | None = None,
        min_credits_required: float | None = None,
        max_monthly_cost: float | None = None,
    ) -> AccountSnapshot:
        slug = validate_slug(slug)
        label = (label or "").strip() or slug
        token = (token or "").strip()
        if not token:
            raise AccountError("Token API akun wajib diisi.")
        encrypted = self._cipher.encrypt(token)
        with self._db.begin() as session:
            if session.scalars(select(UpCloudAccount).where(UpCloudAccount.slug == slug)).first():
                raise AccountError(f"Slug '{slug}' sudah dipakai akun lain.")
            if is_default:
                self._clear_default(session)
            row = UpCloudAccount(
                slug=slug,
                label=label,
                token_encrypted=encrypted,
                token_hint=token_hint(token),
                is_active=is_active,
                is_default=is_default,
                dry_run=dry_run,
                max_servers=max_servers,
                min_credits_required=min_credits_required,
                max_monthly_cost=max_monthly_cost,
            )
            session.add(row)
            session.flush()
            # `Database.begin()` hanya menutup sesi; commit harus eksplisit.
            session.commit()
            snapshot = AccountSnapshot.from_row(row)
            logger.info("akun UpCloud ditambahkan: slug=%s", slug)
            return snapshot

    def update(
        self,
        account_id: int,
        *,
        label: str | None = None,
        token: str | None = None,
        is_active: bool | None = None,
        is_default: bool | None = None,
        dry_run: bool | None = None,
        max_servers: int | None = None,
        min_credits_required: float | None = None,
        max_monthly_cost: float | None = None,
    ) -> AccountSnapshot:
        with self._db.begin() as session:
            row = session.get(UpCloudAccount, account_id)
            if row is None:
                raise AccountError("Akun tidak ditemukan.", code="account_missing", http_status=404)
            if label is not None:
                row.label = label.strip() or row.slug
            if token:
                row.token_encrypted = self._cipher.encrypt(token.strip())
                row.token_hint = token_hint(token)
                # Metadata hasil verifikasi lama tidak berlaku lagi.
                row.username = ""
                row.last_check_ok = None
                row.last_check_message = ""
            if is_active is not None:
                row.is_active = is_active
            if is_default is not None:
                if is_default:
                    self._clear_default(session)
                row.is_default = is_default
            if dry_run is not None:
                row.dry_run = dry_run
            row.max_servers = max_servers
            row.min_credits_required = min_credits_required
            row.max_monthly_cost = max_monthly_cost
            session.flush()
            session.commit()
            return AccountSnapshot.from_row(row)

    def delete(self, account_id: int, *, force: bool = False) -> None:
        """Hapus akun.

        Menolak bila akun masih punya VPS yang tercatat dibuat lewat aplikasi
        dan belum dihapus. Alasannya bukan teknis: token akun ikut terhapus,
        sehingga VPS itu **tetap hidup dan tetap ditagih** di UpCloud tetapi
        tidak lagi bisa dikelola dari sini (yatim). `force=True` melewati
        pemeriksaan ini untuk kasus VPS sudah dihapus manual dari hub UpCloud.
        """
        with self._db.begin() as session:
            row = session.get(UpCloudAccount, account_id)
            if row is None:
                raise AccountError("Akun tidak ditemukan.", code="account_missing", http_status=404)
            total = len(session.scalars(select(UpCloudAccount.id)).all())
            if total <= 1:
                raise AccountError(
                    "Akun terakhir tidak bisa dihapus. Nonaktifkan saja bila tidak dipakai."
                )

            if not force:
                sisa = len(
                    session.scalars(
                        select(CreatedServer.uuid).where(
                            CreatedServer.account_id == account_id,
                            CreatedServer.destroyed_at.is_(None),
                        )
                    ).all()
                )
                if sisa:
                    raise AccountError(
                        f"Akun {row.slug} masih punya {sisa} VPS tercatat. Hapus VPS-nya "
                        "lebih dulu — bila akun ini dihapus, tokennya hilang dan VPS itu "
                        "tetap hidup serta tetap ditagih tanpa bisa dikelola dari sini.",
                        code="account_has_servers",
                        http_status=409,
                    )

            session.delete(row)
            session.commit()

    def record_check(self, account_id: int, *, ok: bool, message: str, username: str = "") -> None:
        with self._db.begin() as session:
            row = session.get(UpCloudAccount, account_id)
            if row is None:
                return
            row.last_checked_at = datetime.now(UTC)
            row.last_check_ok = ok
            row.last_check_message = message[:500]
            if username:
                row.username = username[:80]
            session.commit()

    @staticmethod
    def _clear_default(session) -> None:
        for row in session.scalars(select(UpCloudAccount).where(UpCloudAccount.is_default.is_(True))):
            row.is_default = False


# ---------------------------------------------------------------------------
# Registry service per akun (satu proses)
# ---------------------------------------------------------------------------
@dataclass
class AccountRuntime:
    """Service + client milik satu akun, dipakai ulang selama proses hidup."""

    snapshot: AccountSnapshot
    client: UpCloudClient
    service: UpCloudService


@dataclass
class AccountRegistry:
    """Menyimpan runtime per akun. Wajib ditutup saat aplikasi berhenti."""

    settings: Settings
    store: AccountStore
    # Pabrik client alternatif (dipakai tes agar tidak membuka koneksi nyata).
    client_factory: object | None = None
    _runtimes: dict[int, AccountRuntime] = field(default_factory=dict)
    # Lock sinkron: `for_account` juga dipanggil dari thread (lihat web/deps.py)
    # sehingga `asyncio.Lock` tidak bisa dipakai.
    _lock: threading.Lock = field(default_factory=threading.Lock)
    # Runtime "akun tunggal" lama (dari .env) supaya perilaku mode lama tetap sama.
    legacy_runtime: AccountRuntime | None = None

    # ------------------------------------------------------------------ inti
    async def for_account(self, account: AccountSnapshot) -> AccountRuntime:
        """Runtime untuk akun ini; dibuat sekali lalu dipakai ulang."""
        runtime = self._runtimes.get(account.id)
        if runtime is not None and runtime.snapshot == account:
            return runtime
        with self._lock:
            runtime = self._runtimes.get(account.id)
            if runtime is not None and runtime.snapshot == account:
                return runtime
            if runtime is not None:
                # Setelan akun berubah (mis. token/batas): lepas client lama.
                self._close_quietly(runtime.client)
            account_settings = self._account_settings(account)
            if self.client_factory is not None:
                client = self.client_factory(account_settings)  # type: ignore[operator]
            else:
                client = UpCloudClient(account_settings)
            service = UpCloudService(account_settings, client)
            runtime = AccountRuntime(snapshot=account, client=client, service=service)
            self._runtimes[account.id] = runtime
            logger.info("runtime akun dibuat: slug=%s dry_run=%s", account.slug, service.is_dry_run())
            return runtime

    def _close_quietly(self, client) -> None:
        """Tutup client tanpa peduli loop mana yang sedang berjalan.

        Client bisa dibuat di thread (lewat `asyncio.run`) sehingga `aclose()`
        milik loop lain tidak bisa di-await di sini; sisa koneksi akan dibuang
        saat proses berhenti.
        """
        aclose = getattr(client, "aclose", None)
        if aclose is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is None:
            asyncio.run(aclose())
            return
        loop.create_task(aclose())

    async def for_slug(self, slug: str) -> AccountRuntime | None:
        snapshot = self.store.get_by_slug(slug)
        if snapshot is None or not snapshot.is_active:
            return None
        return await self.for_account(snapshot)

    async def for_id(self, account_id: int) -> AccountRuntime | None:
        snapshot = self.store.get(account_id)
        if snapshot is None or not snapshot.is_active:
            return None
        return await self.for_account(snapshot)

    async def default_runtime(self) -> AccountRuntime | None:
        snapshot = self.store.default()
        if snapshot is None:
            return None
        return await self.for_account(snapshot)

    def default_slug(self) -> str | None:
        """Slug akun bawaan (untuk pengalihan URL lama). Tanpa I/O jaringan."""
        account = self.store.default()
        return account.slug if account is not None else None

    def peek(self, account_id: int) -> AccountRuntime | None:
        """Runtime yang sudah dibuat (tanpa membuat baru). Untuk kode non-async."""
        return self._runtimes.get(account_id)

    def invalidate(self, account_id: int) -> None:
        """Lupakan runtime (dipakai setelah token/setelan akun diubah)."""
        self._runtimes.pop(account_id, None)

    async def aclose(self) -> None:
        async def tutup(client) -> None:
            aclose = getattr(client, "aclose", None)
            if aclose is not None:
                await aclose()

        for runtime in list(self._runtimes.values()):
            await tutup(runtime.client)
        self._runtimes.clear()
        if self.legacy_runtime is not None:
            await tutup(self.legacy_runtime.client)
            self.legacy_runtime = None

    # --------------------------------------------------------------- bantuan
    def _account_settings(self, account: AccountSnapshot) -> Settings:
        """Settings untuk satu akun: token akun + batas yang sudah digabung."""
        token = self.store.token_for(account.id)
        effective = AccountSettings.resolve(account, self.settings)
        return self.settings.model_copy(
            update={
                "upcloud_api_token": type(self.settings.upcloud_api_token)(token),
                "dry_run": effective.dry_run,
                "max_servers": effective.max_servers,
                "min_credits_required": effective.min_credits_required,
                "max_monthly_cost": effective.max_monthly_cost,
            }
        )

    def secrets_for_redaction(self) -> list[str]:
        """Semua token akun, untuk disensor dari log (dipanggil saat start)."""
        values: list[str] = []
        for account in self.store.list_snapshots():
            try:
                values.append(self.store.token_for(account.id))
            except AccountError:
                continue
        return values


def describe_token(token: str) -> str:
    """Ringkasan token untuk log/CLI — tidak pernah memuat token utuh."""
    return mask_token(token)
