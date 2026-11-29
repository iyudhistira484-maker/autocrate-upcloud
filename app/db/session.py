"""Helper sesi database untuk bot dan web."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy.orm import Session, sessionmaker


class Database:
    """Pembungkus kecil: satu session factory untuk proses ini."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def session(self) -> Session:
        return self._session_factory()

    @contextmanager
    def begin(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
        finally:
            session.close()
