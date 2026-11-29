"""Model tabel SQLite.

Keputusan yang mengikat (lihat docs/ARCHITECTURE.md §5):
- Password VPS tidak pernah disimpan.
- Log aktivitas append-only.
- Kuota tetap dihitung dari API UpCloud; `created_servers` hanya atribusi.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class Preset(Base):
    __tablename__ = "presets"
    __table_args__ = (UniqueConstraint("name", name="uq_presets_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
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

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class IdempotencyKey(Base):
    """Kunci pembuatan untuk mencegah pembuatan ganda antar restart."""

    __tablename__ = "idempotency_keys"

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
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    data_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
