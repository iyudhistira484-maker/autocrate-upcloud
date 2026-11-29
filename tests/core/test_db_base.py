"""Engine SQLite: path file, pembuatan folder, dan inisialisasi tabel."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect

from app.db.base import (
    create_db_engine,
    create_session_factory,
    ensure_sqlite_directory,
    init_db,
    sqlite_file_path,
)
from app.db.session import Database


def test_sqlite_file_path_absolut() -> None:
    assert sqlite_file_path("sqlite+pysqlite:////data/autocrate.db") == Path("/data/autocrate.db")


def test_sqlite_file_path_relatif() -> None:
    assert sqlite_file_path("sqlite+pysqlite:///data/autocrate.db") == Path("data/autocrate.db")


def test_sqlite_file_path_in_memory_dan_lainnya() -> None:
    assert sqlite_file_path("sqlite+pysqlite://") is None
    assert sqlite_file_path("sqlite+pysqlite:///:memory:") is None
    assert sqlite_file_path("postgresql+psycopg://user@db/app") is None


def test_ensure_sqlite_directory_membuat_folder(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "deeper" / "app.db"
    ensure_sqlite_directory(f"sqlite+pysqlite:///{target}")
    assert target.parent.is_dir()


def test_ensure_sqlite_directory_aman_untuk_in_memory() -> None:
    ensure_sqlite_directory("sqlite+pysqlite://")  # tidak melempar


def test_database_dari_path_baru_langsung_bisa_dipakai(tmp_path: Path) -> None:
    target = tmp_path / "baru" / "app.db"
    url = f"sqlite+pysqlite:///{target}"
    ensure_sqlite_directory(url)
    engine = create_db_engine(url)
    init_db(engine)
    names = set(inspect(engine).get_table_names())
    assert {"created_servers", "activity_logs", "presets", "settings"} <= names
    database = Database(create_session_factory(engine))
    with database.begin() as session:
        assert session.execute(__import__("sqlalchemy").text("select 1")).scalar() == 1
