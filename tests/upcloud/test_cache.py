"""Test TTL cache untuk data referensi."""

from __future__ import annotations

import asyncio

import pytest

from app.upcloud.cache import TTLCache


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def test_loader_dipanggil_sekali_dalam_ttl() -> None:
    clock = Clock()
    cache = TTLCache(60, clock=clock)
    calls = 0

    async def loader() -> str:
        nonlocal calls
        calls += 1
        return "nilai"

    assert await cache.get_or_load("k", loader) == "nilai"
    assert await cache.get_or_load("k", loader) == "nilai"
    assert calls == 1

    clock.advance(61)
    assert await cache.get_or_load("k", loader) == "nilai"
    assert calls == 2


async def test_refresh_memaksa_loader_ulang() -> None:
    clock = Clock()
    cache = TTLCache(3600, clock=clock)
    values = iter(["a", "b"])

    async def loader() -> str:
        return next(values)

    assert await cache.get_or_load("k", loader) == "a"
    assert await cache.get_or_load("k", loader, refresh=True) == "b"


async def test_kunci_terisolasi() -> None:
    clock = Clock()
    cache = TTLCache(60, clock=clock)

    async def zone_loader() -> str:
        return "zone"

    async def plan_loader() -> str:
        return "plan"

    assert await cache.get_or_load("zones", zone_loader) == "zone"
    assert await cache.get_or_load("plans", plan_loader) == "plan"
    assert cache.snapshot().keys() == {"zones", "plans"}


async def test_permintaan_bersamaan_hanya_satu_loader() -> None:
    clock = Clock()
    cache = TTLCache(60, clock=clock)
    calls = 0

    async def loader() -> str:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return "nilai"

    results = await asyncio.gather(*(cache.get_or_load("k", loader) for _ in range(10)))
    assert results == ["nilai"] * 10
    assert calls == 1


async def test_invalidate() -> None:
    clock = Clock()
    cache = TTLCache(600, clock=clock)

    async def loader() -> str:
        return "x"

    await cache.get_or_load("k", loader)
    assert cache.is_fresh("k")
    assert cache.age_seconds("k") == 0.0
    clock.advance(5)
    assert cache.age_seconds("k") == pytest.approx(5.0)
    cache.invalidate("k")
    assert not cache.is_fresh("k")
    assert cache.age_seconds("k") is None
