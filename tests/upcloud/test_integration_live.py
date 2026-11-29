"""Uji integrasi ke UpCloud nyata (opsional).

Dilewati kecuali variabel `UPCLOUD_API_TOKEN` diisi dan `UPCLOUD_LIVE_TEST=1`.
Semua uji di sini HANYA memakai endpoint baca (GET). Tidak ada pembuatan,
start/stop, atau penghapusan yang dijalankan.
"""

from __future__ import annotations

import os

import pytest

from app.core.config import Settings
from app.upcloud.client import UpCloudClient
from app.upcloud.service import UpCloudService

pytestmark = pytest.mark.integration

if not (os.environ.get("UPCLOUD_API_TOKEN") and os.environ.get("UPCLOUD_LIVE_TEST") == "1"):
    pytest.skip("integrasi UpCloud dilewati (set UPCLOUD_API_TOKEN dan UPCLOUD_LIVE_TEST=1)", allow_module_level=True)


@pytest.fixture
def live_settings() -> Settings:
    return Settings(
        _env_file=None,
        upcloud_api_token=os.environ["UPCLOUD_API_TOKEN"],
        dry_run=True,
        session_secret="x" * 40,
        admin_password_hash="$argon2id$v=19$m=65536,t=3,p=4$abc$def",
    )


async def test_akun_dan_saldo_terbaca(live_settings: Settings) -> None:
    async with UpCloudClient(live_settings) as client:
        service = UpCloudService(live_settings, client)
        account = await service.get_account()
    assert account.username


async def test_zona_plan_template_harga_terbaca(live_settings: Settings) -> None:
    async with UpCloudClient(live_settings) as client:
        service = UpCloudService(live_settings, client)
        zones = await service.list_zones()
        plans = await service.list_plans()
        templates = await service.list_templates()
        prices = await service.get_price_book()
    assert all(zone.id for zone in zones)
    assert all(plan.name for plan in plans)
    assert all(template.uuid for template in templates)
    assert prices.currency


async def test_daftar_server_terbaca(live_settings: Settings) -> None:
    async with UpCloudClient(live_settings) as client:
        service = UpCloudService(live_settings, client)
        servers = await service.list_servers()
    assert isinstance(servers, list)
