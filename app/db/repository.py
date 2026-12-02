"""Akses data terpusat.

Semua query ada di sini supaya handler bot dan route web tidak menulis SQL.
Fungsi menerima `Session` (sinkron) karena SQLite lokal cepat; bot memanggilnya
lewat `asyncio.to_thread` bila perlu.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    DEFAULT_ACCOUNT_ID,
    ActivityLog,
    BotSession,
    CreatedServer,
    IdempotencyKey,
    Preset,
    Setting,
    utcnow,
)

LOG_ACTIONS = (
    "create_server",
    "start_server",
    "stop_server",
    "restart_server",
    "delete_server",
    "destroy_server",
    "create_preset",
    "update_preset",
    "delete_preset",
    "update_settings",
    "refresh_cache",
    "login",
    "logout",
    "login_failed",
    "preset_create",
    "preset_update",
    "preset_delete",
    "settings_update",
    "refresh_reference",
)
LOG_STATUSES = ("ok", "failed", "denied", "pending")


# ---------------------------------------------------------------------------
# Log aktivitas
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LogFilter:
    account_id: int | None = None
    actor_kind: str | None = None
    actor_id: str | None = None
    action: str | None = None
    status: str | None = None
    search: str | None = None
    since_days: int | None = None


def add_log(
    session: Session,
    *,
    actor_kind: str,
    actor_id: str,
    action: str,
    status: str = "ok",
    target_type: str = "server",
    target_id: str = "",
    target_label: str = "",
    message: str = "",
    dry_run: bool = True,
    account_id: int = DEFAULT_ACCOUNT_ID,
) -> ActivityLog:
    entry = ActivityLog(
        account_id=account_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=action,
        status=status,
        target_type=target_type,
        target_id=target_id,
        target_label=target_label,
        message=message[:2000],
        dry_run=1 if dry_run else 0,
    )
    session.add(entry)
    session.commit()

    # Metrik aksi: satu tempat untuk web dan bot, jadi tidak ada aksi yang
    # terlewat dihitung. Kegagalan metrik tidak boleh membatalkan log.
    try:
        from app.core.metrics import global_metrics

        global_metrics().catat_aksi(action, "sukses" if status == "ok" else "gagal")
    except Exception:  # pragma: no cover - metrik tidak pernah boleh memblokir
        pass

    return entry


def list_logs(
    session: Session,
    *,
    filters: LogFilter | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ActivityLog], int]:
    filters = filters or LogFilter()
    stmt = select(ActivityLog)
    count_stmt = select(func.count(ActivityLog.id))

    conditions = []
    if filters.account_id is not None:
        conditions.append(ActivityLog.account_id == filters.account_id)
    if filters.actor_kind:
        conditions.append(ActivityLog.actor_kind == filters.actor_kind)
    if filters.actor_id:
        conditions.append(ActivityLog.actor_id == filters.actor_id)
    if filters.action:
        conditions.append(ActivityLog.action == filters.action)
    if filters.status:
        conditions.append(ActivityLog.status == filters.status)
    if filters.since_days:
        conditions.append(ActivityLog.created_at >= utcnow() - timedelta(days=filters.since_days))
    if filters.search:
        needle = f"%{filters.search.strip()}%"
        conditions.append(
            ActivityLog.target_label.ilike(needle)
            | ActivityLog.target_id.ilike(needle)
            | ActivityLog.message.ilike(needle)
            | ActivityLog.actor_id.ilike(needle)
        )
    for condition in conditions:
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)

    total = session.execute(count_stmt).scalar_one()
    rows = (
        session.execute(stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return list(rows), int(total)


# ---------------------------------------------------------------------------
# Preset
# ---------------------------------------------------------------------------
def list_presets(session: Session, account_id: int = DEFAULT_ACCOUNT_ID) -> list[Preset]:
    stmt = (
        select(Preset)
        .where(Preset.account_id == account_id)
        .order_by(Preset.name)
    )
    return list(session.execute(stmt).scalars().all())


def get_preset(
    session: Session, preset_id: int, account_id: int = DEFAULT_ACCOUNT_ID
) -> Preset | None:
    """Preset hanya terlihat oleh akun pemiliknya (cegah akses silang via id)."""
    preset = session.get(Preset, preset_id)
    if preset is None or preset.account_id != account_id:
        return None
    return preset


def get_preset_by_name(
    session: Session, name: str, account_id: int = DEFAULT_ACCOUNT_ID
) -> Preset | None:
    stmt = select(Preset).where(Preset.name == name, Preset.account_id == account_id)
    return session.execute(stmt).scalar_one_or_none()


def create_preset(session: Session, data: dict[str, Any]) -> Preset:
    preset = Preset(**data)
    session.add(preset)
    session.commit()
    return preset


def update_preset(session: Session, preset: Preset, data: dict[str, Any]) -> Preset:
    for key, value in data.items():
        setattr(preset, key, value)
    preset.updated_at = utcnow()
    session.commit()
    return preset


def delete_preset(session: Session, preset: Preset) -> None:
    session.delete(preset)
    session.commit()


# ---------------------------------------------------------------------------
# Registry server yang dibuat aplikasi
# ---------------------------------------------------------------------------
def register_created_server(
    session: Session,
    *,
    account_id: int = DEFAULT_ACCOUNT_ID,
    uuid: str,
    title: str,
    hostname: str,
    zone: str,
    plan: str,
    template_uuid: str,
    storage_size_gb: int,
    actor_kind: str,
    actor_id: str,
) -> CreatedServer:
    row = session.get(CreatedServer, uuid) or CreatedServer(uuid=uuid)
    row.account_id = account_id
    row.title = title
    row.hostname = hostname
    row.zone = zone
    row.plan = plan
    row.template_uuid = template_uuid
    row.storage_size_gb = storage_size_gb
    row.created_by_kind = actor_kind
    row.created_by_id = actor_id
    row.created_at = row.created_at or utcnow()
    row.destroyed_at = None
    session.merge(row)
    session.commit()
    return row


def mark_server_destroyed(session: Session, uuid: str) -> None:
    row = session.get(CreatedServer, uuid)
    if row is not None:
        row.destroyed_at = utcnow()
        session.commit()


def get_created_server(
    session: Session, uuid: str, *, account_id: int | None = None
) -> CreatedServer | None:
    """Baris atribusi VPS; bila `account_id` diberikan, hanya baris akun itu.

    Dengan multi-akun, uuid yang sama tidak boleh membuat detail server akun
    lain menampilkan pembuat dari akun yang berbeda.
    """
    row = session.get(CreatedServer, uuid)
    if row is None:
        return None
    if account_id is not None and row.account_id != int(account_id):
        return None
    return row


def list_created_servers(
    session: Session,
    *,
    account_id: int = DEFAULT_ACCOUNT_ID,
    include_destroyed: bool = False,
) -> list[CreatedServer]:
    stmt = (
        select(CreatedServer)
        .where(CreatedServer.account_id == account_id)
        .order_by(CreatedServer.created_at.desc())
    )
    if not include_destroyed:
        stmt = stmt.where(CreatedServer.destroyed_at.is_(None))
    return list(session.execute(stmt).scalars().all())


# ---------------------------------------------------------------------------
# Pengaturan
# ---------------------------------------------------------------------------
SETTING_KEYS = (
    "default_zone",
    "default_plan",
    "default_template_uuid",
    "default_storage_size_gb",
    "default_ssh_public_key",
)


def get_settings_map(session: Session, account_id: int = DEFAULT_ACCOUNT_ID) -> dict[str, str]:
    stmt = select(Setting).where(Setting.account_id == account_id)
    rows = session.execute(stmt).scalars().all()
    return {row.key: row.value for row in rows}


def set_setting(
    session: Session, key: str, value: str, account_id: int = DEFAULT_ACCOUNT_ID
) -> None:
    row = session.get(Setting, {"account_id": account_id, "key": key})
    if row is None:
        row = Setting(account_id=account_id, key=key, value=value)
        session.add(row)
    else:
        row.value = value
        row.updated_at = utcnow()
    session.commit()


def set_settings(
    session: Session, values: dict[str, str], account_id: int = DEFAULT_ACCOUNT_ID
) -> None:
    for key, value in values.items():
        if key not in SETTING_KEYS:
            continue
        row = session.get(Setting, {"account_id": account_id, "key": key})
        if row is None:
            session.add(Setting(account_id=account_id, key=key, value=value))
        else:
            row.value = value
            row.updated_at = utcnow()
    session.commit()


# ---------------------------------------------------------------------------
# Idempotensi
# ---------------------------------------------------------------------------
def begin_idempotent_action(
    session: Session,
    *,
    key: str,
    actor_kind: str,
    actor_id: str,
    action: str = "create_server",
    account_id: int = DEFAULT_ACCOUNT_ID,
) -> tuple[IdempotencyKey, bool]:
    """Klaim kunci. Mengembalikan (row, sudah_ada).

    `sudah_ada=True` berarti aksi ini sudah pernah diklaim; pemanggil harus
    memeriksa `state` sebelum mengulang.
    """
    # Primary key gabungan (account_id, key) sejak skema v2: `session.get` butuh
    # keduanya, bukan hanya `key`.
    identity = {"account_id": int(account_id), "key": key}
    existing = session.get(IdempotencyKey, identity)
    if existing is not None:
        return existing, True
    row = IdempotencyKey(
        account_id=int(account_id),
        key=key,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=action,
        state="pending",
    )
    session.add(row)
    session.commit()
    return row, False


def finish_idempotent_action(
    session: Session,
    key: str,
    *,
    state: str,
    server_uuid: str = "",
    account_id: int = DEFAULT_ACCOUNT_ID,
) -> None:
    row = session.get(IdempotencyKey, {"account_id": int(account_id), "key": key})
    if row is None:
        return
    row.state = state
    row.server_uuid = server_uuid
    row.updated_at = utcnow()
    session.commit()


# ---------------------------------------------------------------------------
# Snapshot FSM bot
# ---------------------------------------------------------------------------
def save_bot_session(session: Session, *, chat_id: int, user_id: int, state: str, data: dict[str, Any]) -> None:
    safe_data = {k: v for k, v in data.items() if k not in {"password", "one_time_password", "token"}}
    row = session.get(BotSession, chat_id)
    if row is None:
        row = BotSession(chat_id=chat_id, user_id=user_id, state=state, data_json=json.dumps(safe_data))
        session.add(row)
    else:
        row.user_id = user_id
        row.state = state
        row.data_json = json.dumps(safe_data)
        row.updated_at = utcnow()
    session.commit()


def delete_bot_session(session: Session, chat_id: int) -> None:
    row = session.get(BotSession, chat_id)
    if row is not None:
        session.delete(row)
        session.commit()


def count_active_bot_sessions(session: Session, *, within_minutes: int = 30) -> int:
    threshold = utcnow() - timedelta(minutes=within_minutes)
    stmt = select(func.count(BotSession.chat_id)).where(BotSession.updated_at >= threshold)
    return int(session.execute(stmt).scalar_one())


def log_summary(session: Session, *, days: int = 7) -> list[tuple[str, int]]:
    since = utcnow() - timedelta(days=days)
    stmt = (
        select(ActivityLog.action, func.count(ActivityLog.id))
        .where(ActivityLog.created_at >= since)
        .group_by(ActivityLog.action)
        .order_by(func.count(ActivityLog.id).desc())
    )
    return [(row[0], int(row[1])) for row in session.execute(stmt).all()]


def count_logs_since(session: Session, since: datetime) -> int:
    stmt = select(func.count(ActivityLog.id)).where(ActivityLog.created_at >= since)
    return int(session.execute(stmt).scalar_one())


def purge_logs_older_than(session: Session, days: int) -> int:
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=days)
    rows = session.execute(select(ActivityLog).where(ActivityLog.created_at < cutoff)).scalars().all()
    for row in rows:
        session.delete(row)
    session.commit()
    return len(rows)


def iter_actions() -> Sequence[str]:
    return LOG_ACTIONS


def iter_statuses() -> Iterable[str]:
    return LOG_STATUSES
