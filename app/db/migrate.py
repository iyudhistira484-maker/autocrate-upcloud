"""Migrasi skema SQLite.

`init_db()` hanya membuat tabel yang belum ada; ia **tidak** bisa menambah kolom
ke tabel yang sudah berisi data. Multi-akun mengubah enam tabel lama, jadi
perubahan bentuk wajib lewat sini.

Aturan yang dipegang:

- **Idempoten**: `init_db()` dipanggil setiap start, jadi migrasi harus aman
  diulang berapa pun.
- **Hanya menambah** tabel/kolom (tidak pernah menghapus), sehingga kode lama
  masih bisa membaca database yang sudah dimigrasi.
- **Backup dulu**: bila ada perubahan nyata, berkas SQLite disalin ke
  `pre-v<N>-<waktu>.db` sebelum menulis.
- **Satu tabel yang harus dibuat ulang**: `presets`, karena SQLite tidak bisa
  mengubah `UNIQUE(name)` menjadi `UNIQUE(account_id, name)`.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, inspect, text

from app.db.base import sqlite_file_path

logger = logging.getLogger(__name__)

# Kolom `account_id` yang ditambahkan ke tabel lama (nama tabel -> ada index?)
# Tabel yang cukup ditambah kolom. `settings` dan `idempotency_keys` TIDAK ada di
# sini karena keduanya dibangun ulang (`_rebuild_pk_tables`) agar `account_id`
# ikut menjadi bagian primary key.
_ACCOUNT_COLUMNS: dict[str, bool] = {
    "activity_logs": True,
    "created_servers": True,
    "bot_sessions": True,
}


def current_version(engine: Engine) -> int:
    """Versi skema yang tercatat, 0 bila belum pernah dimigrasi."""
    if not inspect(engine).has_table("schema_meta"):
        return 0
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT value FROM schema_meta WHERE key = 'schema_version'")
        ).first()
    if row is None:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 0


def _record_version(engine: Engine, version: int) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO schema_meta (key, value) VALUES ('schema_version', :v) "
                "ON CONFLICT(key) DO UPDATE SET value = :v"
            ),
            {"v": str(version)},
        )


def _backup(engine: Engine, version: int) -> Path | None:
    """Salin berkas SQLite sebelum mengubah skema (bukan untuk in-memory)."""
    url = engine.url.render_as_string(hide_password=False)
    path = sqlite_file_path(url)
    if path is None or not path.is_file():
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"pre-v{version}-{stamp}.db")
    try:
        # `.backup` lewat API sqlite lebih aman daripada menyalin berkas saat WAL aktif.
        with sqlite3.connect(path) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
    except Exception:  # pragma: no cover - jalur darurat
        shutil.copy2(path, target)
    logger.info("backup database sebelum migrasi: %s", target.name)
    return target


def _columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def _add_account_columns(engine: Engine) -> list[str]:
    """Tambahkan `account_id` ke tabel lama. Kembalikan daftar tabel yang berubah."""
    changed: list[str] = []
    inspector = inspect(engine)
    for table, with_index in _ACCOUNT_COLUMNS.items():
        if not inspector.has_table(table):
            continue
        if "account_id" in _columns(engine, table):
            continue
        with engine.begin() as conn:
            conn.execute(
                text(f"ALTER TABLE {table} ADD COLUMN account_id INTEGER NOT NULL DEFAULT 1")
            )
            if with_index:
                conn.execute(
                    text(f"CREATE INDEX IF NOT EXISTS ix_{table}_account_id ON {table} (account_id)")
                )
        changed.append(table)
    return changed


def _rebuild_presets(engine: Engine) -> bool:
    """Buat ulang `presets` agar unik per akun.

    SQLite tidak mendukung `ALTER TABLE ... DROP CONSTRAINT`, jadi tabel disalin
    ke tabel sementara, dibuat baru dengan constraint yang benar, lalu isinya
    dikembalikan. Dijalankan di dalam satu transaksi.
    """
    inspector = inspect(engine)
    if not inspector.has_table("presets"):
        return False
    columns = _columns(engine, "presets")
    # Kolom `account_id` boleh belum ada (database v1): isinya diisi default 1.
    # Sudah benar bila constraint baru ada.
    unique_names = {
        tuple(constraint.get("column_names") or [])
        for constraint in inspector.get_unique_constraints("presets")
    }
    if ("account_id", "name") in unique_names:
        return False

    account_expr = "account_id" if "account_id" in columns else "1"
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS presets_migrasi"))
        conn.execute(text("CREATE TABLE presets_migrasi AS SELECT * FROM presets"))
        conn.execute(text("DROP TABLE presets"))
        conn.execute(
            text(
                """
                CREATE TABLE presets (
                    id INTEGER NOT NULL PRIMARY KEY,
                    account_id INTEGER NOT NULL DEFAULT 1,
                    name VARCHAR(60) NOT NULL,
                    zone VARCHAR(15) NOT NULL,
                    plan VARCHAR(64) NOT NULL,
                    template_uuid VARCHAR(36) NOT NULL,
                    template_title VARCHAR(120) NOT NULL DEFAULT '',
                    storage_size_gb INTEGER NOT NULL,
                    storage_tier VARCHAR(16) NOT NULL DEFAULT 'maxiops',
                    notes TEXT NOT NULL DEFAULT '',
                    created_by_kind VARCHAR(16) NOT NULL DEFAULT 'web',
                    created_by_id VARCHAR(64) NOT NULL DEFAULT '',
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    CONSTRAINT uq_presets_account_name UNIQUE (account_id, name)
                )
                """
            )
        )
        conn.execute(
            text(
                f"""
                INSERT INTO presets (
                    id, account_id, name, zone, plan, template_uuid, template_title,
                    storage_size_gb, storage_tier, notes, created_by_kind,
                    created_by_id, created_at, updated_at
                )
                SELECT id, {account_expr}, name, zone, plan, template_uuid,
                       template_title, storage_size_gb, storage_tier, notes,
                       created_by_kind, created_by_id, created_at, updated_at
                FROM presets_migrasi
                """
            )
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_presets_account_id ON presets (account_id)"))
        conn.execute(text("DROP TABLE presets_migrasi"))
    return True


def _rebuild_pk_tables(engine: Engine) -> list[str]:
    """`settings` dan `idempotency_keys` perlu `account_id` di primary key."""
    changed: list[str] = []
    inspector = inspect(engine)

    if inspector.has_table("settings"):
        # `constrained_columns` berisi NAMA kolom (bukan dict).
        pk = list(inspector.get_pk_constraint("settings")["constrained_columns"] or [])
        if pk == ["key"]:
            with engine.begin() as conn:
                conn.execute(text("DROP TABLE IF EXISTS settings_migrasi"))
                conn.execute(text("CREATE TABLE settings_migrasi AS SELECT * FROM settings"))
                conn.execute(text("DROP TABLE settings"))
                conn.execute(
                    text(
                        """
                        CREATE TABLE settings (
                            account_id INTEGER NOT NULL DEFAULT 1,
                            key VARCHAR(64) NOT NULL,
                            value TEXT NOT NULL DEFAULT '',
                            updated_at DATETIME NOT NULL,
                            PRIMARY KEY (account_id, key)
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO settings (account_id, key, value, updated_at) "
                        "SELECT 1, key, value, updated_at FROM settings_migrasi"
                    )
                )
                conn.execute(text("DROP TABLE settings_migrasi"))
            changed.append("settings")

    if inspector.has_table("idempotency_keys"):
        pk = list(inspector.get_pk_constraint("idempotency_keys")["constrained_columns"] or [])
        if pk == ["key"]:
            with engine.begin() as conn:
                conn.execute(text("DROP TABLE IF EXISTS idem_migrasi"))
                conn.execute(text("CREATE TABLE idem_migrasi AS SELECT * FROM idempotency_keys"))
                conn.execute(text("DROP TABLE idempotency_keys"))
                conn.execute(
                    text(
                        """
                        CREATE TABLE idempotency_keys (
                            account_id INTEGER NOT NULL DEFAULT 1,
                            key VARCHAR(128) NOT NULL,
                            actor_kind VARCHAR(16) NOT NULL DEFAULT '',
                            actor_id VARCHAR(64) NOT NULL DEFAULT '',
                            action VARCHAR(32) NOT NULL DEFAULT 'create_server',
                            state VARCHAR(16) NOT NULL DEFAULT 'pending',
                            server_uuid VARCHAR(64) NOT NULL DEFAULT '',
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            PRIMARY KEY (account_id, key)
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO idempotency_keys (
                            account_id, key, actor_kind, actor_id, action, state,
                            server_uuid, created_at, updated_at
                        )
                        SELECT 1, key, actor_kind, actor_id, action, state,
                               server_uuid, created_at, updated_at
                        FROM idem_migrasi
                        """
                    )
                )
                conn.execute(text("DROP TABLE idem_migrasi"))
            changed.append("idempotency_keys")

    return changed


def ensure_default_account(engine: Engine, *, legacy_token: str = "") -> int:
    """Pastikan ada minimal satu akun. Kembalikan id akun default.

    Akun #1 diisi dari `UPCLOUD_API_TOKEN` di `.env` bila tersedia, supaya
    instalasi lama tidak perlu tindakan apa pun setelah upgrade.
    """
    from app.db.base import create_session_factory
    from app.db.models import UpCloudAccount

    session_factory = create_session_factory(engine)
    with session_factory() as session:
        existing = session.query(UpCloudAccount).order_by(UpCloudAccount.id).first()
        if existing is not None:
            return int(existing.id)
        account = UpCloudAccount(
            slug="utama",
            label="Akun utama",
            token_encrypted="",  # diisi oleh pemanggil yang punya kunci enkripsi
            token_hint="",
            is_active=True,
            is_default=True,
        )
        if legacy_token:
            account.token_hint = f"…{legacy_token[-4:]}"
        session.add(account)
        session.commit()
        return int(account.id)


def migrate(engine: Engine) -> int:
    """Terapkan migrasi sampai versi terbaru. Aman dipanggil berulang."""
    from app.db.models import SCHEMA_VERSION
    from app.db.base import Base
    from app.db import models  # noqa: F401  pastikan model terdaftar

    # Buat tabel baru (schema_meta, upcloud_accounts) lebih dulu.
    Base.metadata.create_all(engine)

    start_version = current_version(engine)
    if start_version >= SCHEMA_VERSION:
        _record_version(engine, SCHEMA_VERSION)
        return SCHEMA_VERSION

    if start_version == 0 and not inspect(engine).has_table("presets"):
        # Database baru: `create_all` sudah membuat semuanya dengan bentuk terbaru.
        _record_version(engine, SCHEMA_VERSION)
        return SCHEMA_VERSION

    _backup(engine, start_version)
    changed: list[str] = []
    changed += _add_account_columns(engine)
    if _rebuild_presets(engine):
        changed.append("presets")
    changed += _rebuild_pk_tables(engine)

    # Tabel baru mungkin dibuat sebelum ALTER, jadi pastikan kolomnya ada.
    Base.metadata.create_all(engine)
    _record_version(engine, SCHEMA_VERSION)
    if changed:
        logger.info("migrasi skema v%s -> v%s: %s", start_version, SCHEMA_VERSION, ", ".join(changed))
    return SCHEMA_VERSION
