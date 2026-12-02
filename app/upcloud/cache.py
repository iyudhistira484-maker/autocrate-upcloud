"""Cache TTL untuk data referensi UpCloud.

Data referensi (zone, plan, template, harga) di-cache 1 jam agar dashboard dan
bot tidak menghantam API pada setiap halaman. Isi cache TIDAK dipersistensi ke
disk: setelah restart, data diambil ulang dari API.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class CacheEntry(Generic[T]):
    value: T
    expires_at: float
    stored_at: float


class TTLCache:
    """Cache asyncio-aware: satu loader berjalan per kunci pada satu waktu."""

    def __init__(self, ttl_seconds: float, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._entries: dict[str, CacheEntry[Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()

    async def get_or_load(self, key: str, loader: Callable[[], Awaitable[T]], *, refresh: bool = False) -> T:
        lock = await self._lock_for(key)
        async with lock:
            if not refresh:
                entry = self._entries.get(key)
                if entry is not None and entry.expires_at > self._clock():
                    return entry.value  # type: ignore[return-value]
            value = await loader()
            now = self._clock()
            self._entries[key] = CacheEntry(value=value, expires_at=now + self._ttl, stored_at=now)
            return value

    async def _lock_for(self, key: str) -> asyncio.Lock:
        async with self._global_lock:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    def peek(self, key: str) -> Any | None:
        """Nilai tersimpan tanpa memuat ulang dan tanpa memeriksa kedaluwarsa."""
        entry = self._entries.get(key)
        return entry.value if entry is not None else None

    def set(self, key: str, value: Any) -> None:
        """Simpan nilai dengan TTL cache; dipakai untuk memperbarui hasil loader."""
        now = self._clock()
        self._entries[key] = CacheEntry(value=value, expires_at=now + self._ttl, stored_at=now)

    def invalidate(self, key: str | None = None) -> None:
        if key is None:
            self._entries.clear()
        else:
            self._entries.pop(key, None)

    def age_seconds(self, key: str) -> float | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        return max(self._clock() - entry.stored_at, 0.0)

    def is_fresh(self, key: str) -> bool:
        entry = self._entries.get(key)
        return entry is not None and entry.expires_at > self._clock()

    def snapshot(self) -> dict[str, float]:
        """Kunci cache dan umur dalam detik (untuk halaman Pengaturan)."""
        now = self._clock()
        return {key: round(max(now - entry.stored_at, 0.0), 1) for key, entry in self._entries.items()}
