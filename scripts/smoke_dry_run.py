"""Smoke test Tahap 2 tanpa akun UpCloud.

Menjalankan seluruh alur service (baca data referensi → precheck → buat VPS →
stop → start → hapus) dengan API UpCloud dipalsukan memakai `respx`. Berguna
untuk memeriksa jalur end-to-end sebelum bot dan web ada.

Jalankan:
    python -m scripts.smoke_dry_run
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import respx

from app.core.config import Settings
from app.core.formatting import format_currency, format_datetime, status_label
from app.upcloud.client import UpCloudClient
from app.upcloud.service import Actor, UpCloudService
from tests.conftest import BASE_URL, TEST_TOKEN, load_fixture

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= smoke@local"


async def main() -> int:
    settings = Settings(
        _env_file=None,
        upcloud_api_token=TEST_TOKEN,
        upcloud_api_base_url=BASE_URL,
        dry_run=True,
        session_secret="x" * 40,
        admin_password_hash="$argon2id$v=19$m=65536,t=3,p=4$abc$def",
        upcloud_backoff_base_seconds=0.01,
    )

    with respx.mock(assert_all_called=False) as mock:
        for path, fixture in (
            ("/account", "account.json"),
            ("/zone", "zones.json"),
            ("/plan", "plans.json"),
            ("/storage/template", "templates.json"),
            ("/price", "prices.json"),
            ("/storage", "storages.json"),
            ("/server", "servers.json"),
        ):
            mock.get(f"{BASE_URL}{path}").mock(return_value=httpx.Response(200, json=load_fixture(fixture)))
        mock.post(f"{BASE_URL}/server").mock(
            return_value=httpx.Response(202, json=load_fixture("server_create_response.json"))
        )

        client = UpCloudClient(settings)
        service = UpCloudService(settings, client, poll_interval=0)
        actor = Actor(kind="web", id="admin", label="admin")

        print("== Data referensi")
        account = await service.get_account()
        zones = await service.list_zones()
        plans = await service.list_plans()
        templates = await service.list_templates()
        print(f"akun={account.username} saldo={account.total_credits:.2f}")
        print(f"zona publik={[z.id for z in zones if z.public]}")
        print(f"plan={len(plans)} template={len(templates)}")
        print(f"server aktif={len(await service.list_servers())}")

        print("\n== Resolusi spec & estimasi biaya")
        spec = await service.resolve_spec(
            hostname="smoke-1.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            template_uuid=templates[0].uuid,
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
        estimate = await service.estimate_cost(spec)
        for line in estimate.lines:
            print(f"  {line.label:<34} {format_currency(line.amount_monthly, estimate.currency):>14}")
        print(f"  {'Total estimasi bulanan':<34} {format_currency(estimate.monthly_total, estimate.currency):>14}")

        print("\n== Pembuatan (dry-run: tidak ada POST /server ke UpCloud)")
        result = await service.create_server(spec, actor)
        server = result.server
        print(f"uuid={server.uuid}")
        print(f"status={status_label(server.state)} ip={server.primary_ip}")
        print(f"dibuat={format_datetime(server.created_at, tz='Asia/Jakarta')}")

        print("\n== Siklus daya")
        print("stop   ->", status_label((await service.stop_server(server.uuid, actor)).state))
        print("start  ->", status_label((await service.start_server(server.uuid, actor)).state))
        print("restart->", status_label((await service.restart_server(server.uuid, actor)).state))

        print("\n== Hapus dengan konfirmasi hostname")
        await service.destroy_server(server.uuid, server.hostname, actor)
        tersisa = service.dry_state.get_server(server.uuid)
        print("tersisa:", tersisa)

        tulis = [
            call.request.method
            for route in mock.routes
            for call in route.calls
            if call.request.method != "GET"
        ]
        print("\n== Request tulis ke UpCloud:", "tidak ada (dry-run)" if not tulis else tulis)
        await client.aclose()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
