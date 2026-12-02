"""Migrasi skema v1 -> v2 (multi-akun).

Fokus: database lama yang **sudah berisi data** harus naik versi tanpa kehilangan
baris, tanpa membuat nama preset lama bentrok, dan migrasi harus aman diulang.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import text

from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.migrate import current_version, migrate
from app.db.models import SCHEMA_VERSION

# Skema v1 apa adanya (sebelum multi-akun). Sengaja ditulis manual agar tes
# benar-benar menguji database lama, bukan hasil `create_all` versi baru.


V1_SQL = """
CREATE TABLE presets (
    id INTEGER NOT NULL PRIMARY KEY,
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
    CONSTRAINT uq_presets_name UNIQUE (name)
);
CREATE TABLE activity_logs (
    id INTEGER NOT NULL PRIMARY KEY,
    created_at DATETIME NOT NULL,
    actor_kind VARCHAR(16) NOT NULL,
    actor_id VARCHAR(64) NOT NULL DEFAULT '',
    action VARCHAR(32) NOT NULL,
    target_type VARCHAR(16) NOT NULL DEFAULT 'server',
    target_id VARCHAR(64) NOT NULL DEFAULT '',
    target_label VARCHAR(120) NOT NULL DEFAULT '',
    status VARCHAR(16) NOT NULL DEFAULT 'ok',
    message TEXT NOT NULL DEFAULT '',
    dry_run INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE created_servers (
    uuid VARCHAR(64) NOT NULL PRIMARY KEY,
    title VARCHAR(120) NOT NULL DEFAULT '',
    hostname VARCHAR(255) NOT NULL,
    zone VARCHAR(15) NOT NULL DEFAULT '',
    plan VARCHAR(64) NOT NULL DEFAULT '',
    template_uuid VARCHAR(36) NOT NULL DEFAULT '',
    storage_size_gb INTEGER NOT NULL DEFAULT 0,
    created_by_kind VARCHAR(16) NOT NULL DEFAULT '',
    created_by_id VARCHAR(64) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    destroyed_at DATETIME
);
CREATE TABLE settings (
    key VARCHAR(64) NOT NULL PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_at DATETIME NOT NULL
);
CREATE TABLE idempotency_keys (
    key VARCHAR(128) NOT NULL PRIMARY KEY,
    actor_kind VARCHAR(16) NOT NULL DEFAULT '',
    actor_id VARCHAR(64) NOT NULL DEFAULT '',
    action VARCHAR(32) NOT NULL DEFAULT 'create_server',
    state VARCHAR(16) NOT NULL DEFAULT 'pending',
    server_uuid VARCHAR(64) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE TABLE bot_sessions (
    chat_id INTEGER NOT NULL PRIMARY KEY,
    user_id INTEGER NOT NULL,
    state VARCHAR(64) NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{}',
    updated_at DATETIME NOT NULL
);
INSERT INTO presets (id, name, zone, plan, template_uuid, template_title,
    storage_size_gb, storage_tier, notes, created_by_kind, created_by_id,
    created_at, updated_at)
VALUES (1, 'web-kecil', 'fi-hel1', '1xCPU-1GB', '01000000-0000-4000-9000-000000000001',
        'Debian 12', 25, 'maxiops', 'catatan lama', 'web', 'admin',
        '2026-01-01 00:00:00', '2026-01-01 00:00:00');
INSERT INTO activity_logs (id, created_at, actor_kind, actor_id, action, target_label, status, message, dry_run)
VALUES (1, '2026-01-01 00:00:00', 'web', 'admin', 'create_preset', 'web-kecil', 'ok', 'Log lama', 1);
INSERT INTO created_servers (uuid, title, hostname, zone, plan, template_uuid, storage_size_gb,
    created_by_kind, created_by_id, created_at)
VALUES ('dry-0001', 'web-1', 'web-1.example.com', 'fi-hel1', '1xCPU-1GB',
        '01000000-0000-4000-9000-000000000001', 25, 'web', 'admin', '2026-01-01 00:00:00');
INSERT INTO settings (key, value, updated_at)
VALUES ('default_zone', 'fi-hel1', '2026-01-01 00:00:00');
INSERT INTO idempotency_keys (key, actor_kind, actor_id, created_at, updated_at)
VALUES ('kunci-lama', 'web', 'admin', '2026-01-01 00:00:00', '2026-01-01 00:00:00');
INSERT INTO bot_sessions (chat_id, user_id, state, data_json, updated_at)
VALUES (111, 111, 'idle', '{}', '2026-01-01 00:00:00');
"""


def _v1_database(tmp_path: Path) -> str:
    path = tmp_path / "v1.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(V1_SQL)
    return f"sqlite+pysqlite:///{path}"


def test_migrasi_dari_v1_mempertahankan_semua_data(tmp_path: Path) -> None:
    url = _v1_database(tmp_path)
    engine = create_db_engine(url)
    assert current_version(engine) == 0

    assert migrate(engine) == SCHEMA_VERSION
    assert current_version(engine) == SCHEMA_VERSION

    with engine.connect() as conn:
        preset = conn.execute(
            text("SELECT name, account_id, storage_size_gb, notes FROM presets")
        ).one()
        assert preset.name == "web-kecil"
        assert preset.account_id == 1
        assert preset.storage_size_gb == 25
        assert preset.notes == "catatan lama"

        assert conn.execute(text("SELECT count(*) FROM activity_logs")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM created_servers")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM settings")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM idempotency_keys")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM bot_sessions")).scalar() == 1
        # Tabel baru tersedia.
        assert conn.execute(text("SELECT count(*) FROM upcloud_accounts")).scalar() == 0


def test_preset_unik_per_akun_setelah_migrasi(tmp_path: Path) -> None:
    """Akun lain boleh memakai nama preset yang sama; akun sama tidak."""
    engine = create_db_engine(_v1_database(tmp_path))
    migrate(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO presets (account_id, name, zone, plan, template_uuid,"
                " storage_size_gb, created_at, updated_at) VALUES"
                " (2, 'web-kecil', 'fi-hel1', '1xCPU-1GB', 'x', 25, '2026-01-01', '2026-01-01')"
            )
        )
    with engine.begin() as conn:
        try:
            conn.execute(
                text(
                    "INSERT INTO presets (account_id, name, zone, plan, template_uuid,"
                    " storage_size_gb, created_at, updated_at) VALUES"
                    " (1, 'web-kecil', 'fi-hel1', '1xCPU-1GB', 'x', 25, '2026-01-01', '2026-01-01')"
                )
            )
        except Exception:
            pass
        else:  # pragma: no cover - kegagalan berarti constraint hilang
            raise AssertionError("nama preset ganda dalam satu akun seharusnya ditolak")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM presets")).scalar() == 2


def test_migrasi_idempoten(tmp_path: Path) -> None:
    """`init_db()` dipanggil setiap start; migrasi tidak boleh merusak apa pun."""
    engine = create_db_engine(_v1_database(tmp_path))
    migrate(engine)
    for _ in range(3):
        init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM presets")).scalar() == 1
    assert current_version(engine) == SCHEMA_VERSION


def test_database_baru_langsung_versi_terbaru(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'baru.db'}")
    init_db(engine)
    assert current_version(engine) == SCHEMA_VERSION


def test_migrasi_membuat_backup_berkas(tmp_path: Path) -> None:
    """Berkas backup dibuat sebelum tabel diubah."""
    engine = create_db_engine(_v1_database(tmp_path))
    migrate(engine)
    backups = list(tmp_path.glob("pre-v0-*.db"))
    assert backups, "backup pra-migrasi tidak dibuat"
    # Backup berisi data lama (masih skema v1: presets tanpa account_id).
    with sqlite3.connect(backups[0]) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(presets)")}
    assert "account_id" not in columns


def test_init_db_tanpa_migrasi_untuk_tes_lama(tmp_path: Path) -> None:
    """`init_db(migrate=False)` harus tetap membuat tabel tanpa menyentuh versi."""
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'tanpa.db'}")
    init_db(engine, migrate=False)
    assert current_version(engine) == 0


def test_upcloud_accounts_menyimpan_token_terenkripsi(tmp_path: Path) -> None:
    from app.core.crypto import TokenCipher, token_hint

    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'akun.db'}")
    init_db(engine)
    cipher = TokenCipher.from_key("kunci-enkripsi-uji-yang-cukup-panjang")
    token = "ucat_token_rahasia_abcdef123456"
    encrypted = cipher.encrypt(token)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        from app.db.models import UpCloudAccount

        session.add(
            UpCloudAccount(
                slug="lab",
                label="Lab",
                token_encrypted=encrypted,
                token_hint=token_hint(token),
            )
        )
        session.commit()

    with sqlite3.connect(tmp_path / "akun.db") as conn:
        raw = conn.execute("SELECT token_encrypted, token_hint FROM upcloud_accounts").fetchone()
    assert token not in raw[0], "token tersimpan sebagai plaintext!"
    assert cipher.decrypt(raw[0]) == token
    assert raw[1] == "…3456"
