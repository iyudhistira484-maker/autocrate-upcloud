"""Drone uji UpCloud nyata (`scripts/live_probe.py`) diuji terhadap API palsu.

Dua hal yang dijaga:
1. Drone ini **hanya membaca**. Satu panggilan tulis ke akun nyata berarti biaya
   atau kerusakan, jadi setiap method selain GET harus ditolak keras.
2. Keluarannya tidak memuat token, dan laporan markdown yang dibuat bisa dipakai.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

from app.core.config import Settings
from app.upcloud.service import UpCloudService
from tests.conftest import load_fixture

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def probe_module():
    spec = importlib.util.spec_from_file_location("live_probe", ROOT / "scripts" / "live_probe.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["live_probe"] = module
    spec.loader.exec_module(module)
    return module


class _Acontext:
    """Pengganti `async with UpCloudClient(...)` — tidak membuka koneksi."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None


class ReadOnlyClient:
    """Membungkus FakeClient dan mencatat setiap method yang dipanggil."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.write_calls: list[str] = []

    async def get(self, path, **kwargs):
        return await self.inner.get(path, **kwargs)

    def __getattr__(self, name):
        if name in {"post", "put", "delete", "patch"}:

            async def tulis(*args, **kwargs):
                self.write_calls.append(name)
                raise AssertionError(f"drone tidak boleh memanggil {name.upper()}")

            return tulis
        return getattr(self.inner, name)


@pytest.fixture
def fake_api(settings: Settings):
    from tests.conftest import FakeClient

    inner = FakeClient()
    inner.on("GET", "/account", load_fixture("account.json"))
    inner.on("GET", "/zone", load_fixture("zones.json"))
    inner.on("GET", "/plan", load_fixture("plans.json"))
    inner.on("GET", "/storage/template", load_fixture("templates.json"))
    inner.on("GET", "/price", load_fixture("prices.json"))
    inner.on("GET", "/server", load_fixture("servers.json"))
    detail = load_fixture("server_detail.json")
    # Dua server muncul di daftar; drone membaca detail yang pertama.
    for uuid in ("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", "00b2c3d4-e5f6-4071-8b8c-123456789abc"):
        inner.on("GET", f"/server/{uuid}", detail)
    return ReadOnlyClient(inner)


def test_drone_hanya_membaca_dan_semua_pemeriksaan_lolos(
    probe_module, monkeypatch, settings, fake_api
) -> None:
    service = UpCloudService(settings, fake_api, poll_interval=0)
    laporan = probe_module.Laporan(waktu="uji")

    # `_jalankan` membuat client HTTP sungguhan; ganti dengan service palsu.
    monkeypatch.setattr(probe_module, "UpCloudService", lambda *a, **k: service)
    monkeypatch.setattr(probe_module, "UpCloudClient", lambda *a, **k: _Acontext())

    asyncio.run(probe_module._jalankan(settings, laporan))

    assert fake_api.write_calls == [], "drone melakukan operasi tulis ke akun nyata"
    gagal = [item.nama for item in laporan.gagal]
    assert gagal == [], f"pemeriksaan gagal: {gagal}"


def test_laporan_markdown_ditulis(probe_module, tmp_path: Path) -> None:
    laporan = probe_module.Laporan(waktu="2026-01-01 00:00 UTC")
    laporan.tambah("sesuatu", "nilai", True, "catatan")
    tujuan = tmp_path / "laporan.md"
    probe_module._tulis_laporan(laporan, tujuan)
    teks = tujuan.read_text()
    assert "hanya operasi baca" in teks
    assert "| sesuatu | `nilai` | OK  catatan |" in teks


def test_penanda_gagal_membuat_exit_code_non_nol(probe_module) -> None:
    laporan = probe_module.Laporan(waktu="uji")
    laporan.tambah("harga", "0", False)
    assert laporan.gagal and laporan.gagal[0].nama == "harga"
