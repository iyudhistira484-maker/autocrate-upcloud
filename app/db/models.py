"""Model tabel SQLite.

Keputusan yang mengikat (lihat docs/ARCHITECTURE.md §5):
- Password VPS tidak pernah disimpan.
- Log aktivitas append-only.
- Kuota tetap dihitung dari API UpCloud; `created_servers` hanya atribusi.
- Token akun UpCloud disimpan terenkripsi (`token_encrypted`), tidak pernah
  dikirim ke browser/log (lihat docs/MULTI-ACCOUNT-PLAN.md §2.3).

Versi skema ada di `SCHEMA_VERSION`; perubahan bentuk tabel wajib lewat
`app/db/migrate.py` (lihat docs/MULTI-ACCOUNT-PLAN.md §2.7).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


# Versi bentuk database. Dinaikkan setiap kali `migrate` perlu mengubah tabel.
SCHEMA_VERSION = 2

# Akun #1 adalah akun bawaan (dibuat dari UPCLOUD_API_TOKEN saat migrasi).
DEFAULT_ACCOUNT_ID = 1


class SchemaMeta(Base):
    """Satu baris berisi versi skema yang sudah diterapkan."""

    __tablename__ = "schema_meta"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class UpCloudAccount(Base):
    """Satu akun UpCloud (satu token API).

    Token disimpan terenkripsi dengan `ACCOUNTS_ENCRYPTION_KEY`; hanya
    `token_hint` (4 karakter terakhir) yang boleh tampil di UI.
    """

    __tablename__ = "upcloud_accounts"
    __table_args__ = (UniqueConstraint("slug", name="uq_upcloud_accounts_slug"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    # Cache username UpCloud; diisi saat verifikasi token.
    username: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    token_encrypted: Mapped[str] = mapped_column(Text, nullable=False, default="")
    token_hint: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Integer, nullable=False, default=1)
    is_default: Mapped[bool] = mapped_column(Integer, nullable=False, default=0)
    # Batas per akun. None/0 = pakai nilai global dari .env.
    max_servers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_credits_required: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_monthly_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Akun uji boleh tetap DRY_RUN walau global false (tidak sebaliknya).
    dry_run: Mapped[bool] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_check_ok: Mapped[bool | None] = mapped_column(Integer, nullable=True)
    last_check_message: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Preset(Base):
    __tablename__ = "presets"
    # Nama preset unik PER AKUN: zona/plan berbeda antar akun, jadi nama yang
    # sama di akun lain adalah hal yang wajar.
    __table_args__ = (UniqueConstraint("account_id", "name", name="uq_presets_account_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1, index=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    zone: Mapped[str] = mapped_column(String(15), nullable=False)
    plan: Mapped[str] = mapped_column(String(64), nullable=False)
    template_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    template_title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    storage_size_gb: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="maxiops")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="web")
    created_by_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False, default="server")
    target_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok", index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dry_run: Mapped[bool] = mapped_column(Integer, nullable=False, default=1)


class CreatedServer(Base):
    """Registry VPS yang dibuat lewat aplikasi (atribusi pembuat)."""

    __tablename__ = "created_servers"

    uuid: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    zone: Mapped[str] = mapped_column(String(15), nullable=False, default="")
    plan: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    template_uuid: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    storage_size_gb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    created_by_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Setting(Base):
    """Preferensi UI non-rahasia."""

    __tablename__ = "settings"

    account_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class IdempotencyKey(Base):
    """Kunci pembuatan untuk mencegah pembuatan ganda antar restart."""

    __tablename__ = "idempotency_keys"

    account_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(32), nullable=False, default="create_server")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    server_uuid: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BotSession(Base):
    """Snapshot state FSM bot (read-only di luar bot).

    Disimpan agar percakapan panjang tidak hilang saat proses restart, dan agar
    halaman Log/Pengaturan bisa menampilkan ringkasan percakapan aktif.
    Isi `data` TIDAK boleh memuat password atau token.
    """

    __tablename__ = "bot_sessions"

    chat_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Akun yang sedang dipilih di percakapan ini (multi-akun, lihat /akun).
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    data_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
