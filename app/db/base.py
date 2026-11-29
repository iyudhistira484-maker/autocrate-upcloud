"""Engine dan basis deklaratif SQLAlchemy.

SQLite dipakai dengan pragma yang aman untuk aplikasi kecil:
- `journal_mode=WAL` agar pembacaan tidak terblokir penulisan,
- `foreign_keys=ON`,
- `busy_timeout` agar penulisan bersamaan menunggu, bukan langsung gagal.
"""

from __future__ import annotations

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


def init_db(engine: Engine) -> None:
    """Buat tabel yang belum ada. Idempoten; aman dipanggil setiap start."""
    from app.db import models  # noqa: F401  (pastikan model terdaftar)

    Base.metadata.create_all(engine)


def engine_from_settings(settings: Settings) -> Engine:
    return create_db_engine(str(settings.database_url), echo=settings.sql_echo)
