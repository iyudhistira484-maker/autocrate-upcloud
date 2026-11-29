"""Engine dan basis deklaratif SQLAlchemy.

SQLite dipakai dengan pragma yang aman untuk aplikasi kecil:
- `journal_mode=WAL` agar pembacaan tidak terblokir penulisan,
- `foreign_keys=ON`,
- `busy_timeout` agar penulisan bersamaan menunggu, bukan langsung gagal.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings


class Base(DeclarativeBase):
    pass


def _install_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _record):  # pragma: no cover - dijalankan driver
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    """Buat engine dari URL. SQLite in-memory memakai StaticPool."""
    is_memory = url in {"sqlite+pysqlite://", "sqlite+pysqlite:///:memory:", "sqlite://"} or ":memory:" in url
    kwargs: dict[str, object] = {"echo": echo, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
        if is_memory:
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite") and not is_memory:
        _install_sqlite_pragmas(engine)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db(engine: Engine, *, migrate: bool = True) -> None:
    """Buat tabel yang belum ada, lalu terapkan migrasi skema.

    Idempoten; aman dipanggil setiap start. Migrasi hanya mengubah tabel bila
    versi skema di database lebih lama (lihat `app/db/migrate.py`).
    """
    from app.db import models  # noqa: F401  (pastikan model terdaftar)

    Base.metadata.create_all(engine)
    if migrate:
        from app.db.migrate import migrate as run_migrations

        run_migrations(engine)


def sqlite_file_path(url: str) -> Path | None:
    """Path berkas SQLite dari URL, atau None untuk in-memory / non-SQLite."""
    prefix = "sqlite+pysqlite:///"
    if not url.startswith(prefix):
        return None
    raw = url[len(prefix) :]
    if not raw or raw == ":memory:" or raw.startswith("file:"):
        return None
    # URL absolut menulis empat garis miring: sqlite+pysqlite:////data/app.db,
    # sehingga `raw` sudah diawali "/" dan Path menanganinya sebagai absolut.
    return Path(raw)


def ensure_sqlite_directory(url: str) -> None:
    """Buat folder induk berkas SQLite bila belum ada (mis. `/data` belum dibuat)."""
    path = sqlite_file_path(url)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)


def engine_from_settings(settings: Settings) -> Engine:
    url = str(settings.database_url)
    ensure_sqlite_directory(url)
    return create_db_engine(url, echo=settings.sql_echo)
