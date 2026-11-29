"""Helper async untuk fixture web: menjalankan coroutine dari test sinkron."""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def run(coro: Coroutine[Any, Any, T]) -> T:
    """Jalankan coroutine di event loop baru (TestClient punya loop sendiri)."""
    return asyncio.run(coro)
