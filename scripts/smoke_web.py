"""Smoke test dashboard tanpa jaringan dan tanpa akun UpCloud.

Dipakai dua cara:

1. Di image Docker (tidak ada folder `tests/`): `httpx.MockTransport` membalas
   respons UpCloud contoh yang ditulis langsung di berkas ini.
2. Di checkout pengembangan: sama, tetap mandiri tanpa impor test.

Alur yang diperiksa: login → daftar → form buat → estimasi biaya → buat VPS
(DRY_RUN) → progres sampai `started` + password sekali tampil → detail → log →
pengaturan (token tidak bocor) → healthz.

    python -m scripts.smoke_web           # keluar 0 bila semua langkah OK
    docker run --rm autocrate-upcloud:local python -m scripts.smoke_web
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.session import Database
from app.upcloud.service import UpCloudService
from app.web.app import build_web_app
from app.web.security import hash_password

PASSWORD = "smoke-rahasia-123"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
TEMPLATE_UUID = "01000000-0000-4000-9000-000000000001"

# Data contoh seminimal mungkin agar tidak bergantung pada fixtures test.
# Bentuk field mengikuti respons API 1.3 yang sudah dipakai service layer
# (lihat docs/UPCLOUD-API.md).
ACCOUNT = {
    "account": {
        "username": "contoh-user",
        "credits": 42.5,
        "credits_breakdown": {
            "total_credits": 42.5,
            "account_credits": {"paid_credits": 42.5, "debt_credits": 0, "max_debt": 0},
        },
        "trial_mode": "0",
        "resource_limits": {"cores": 16, "memory": 32768, "storage": 500},
    }
}
ZONES = {
    "zones": {
        "zone": [
            {"id": "fi-hel1", "description": "Finland, Helsinki", "public": "yes"},
            {"id": "de-fra1", "description": "Germany, Frankfurt", "public": "yes"},
        ]
    }
}
PLANS = {
    "plans": {
        "plan": [
            {
                "name": "1xCPU-1GB",
                "core_number": 1,
                "memory_amount": 1024,
                "storage_size": 25,
                "storage_tier": "maxiops",
                "public_traffic_out": 1024,
                "family": "general_purpose",
                "current_offering": "yes",
            }
        ]
    }
}
TEMPLATES = {
    "storages": {
        "storage": [
            {
                "uuid": TEMPLATE_UUID,
                "title": "Debian GNU/Linux 12 (Bookworm)",
                "type": "template",
                "template_type": "cloud-init",
                "access": "public",
                "size": 4,
                "license": 0,
                "state": "online",
            }
        ]
    }
}
PRICES = {
    "prices": {
        "currency": "USD",
        "zone": [
            {
                "name": "fi-hel1",
                "server_core": {"amount": 1, "price": 2.4},
                "server_memory": {"amount": 256, "price": 0.9},
                "storage_maxiops": {"amount": 1, "price": 0.06},
                "storage_template": {"amount": 1, "price": 0.028},
                "ip_address": {"amount": 1, "price": 0.3},
            }
        ],
    }
}
SERVERS = {"servers": {"server": []}}


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.startswith("/1.3"):
        path = path[len("/1.3") :]
    table = {
        "/account": ACCOUNT,
        "/zone": ZONES,
        "/plan": PLANS,
        "/storage/template": TEMPLATES,
        "/price": PRICES,
        "/server": SERVERS,
        "/storage": {"storages": {"storage": []}},
    }
    if request.method == "GET" and path in table:
        return httpx.Response(200, json=table[path])
    return httpx.Response(
        404, json={"error": {"error_code": "SMOKE", "error_message": f"mock {path}"}}
    )


def _fail(step: str, detail: str) -> int:
    print(f"GAGAL {step}: {detail}")
    return 1


def main() -> int:
    from fastapi.testclient import TestClient

    from app.upcloud.client import UpCloudClient

    settings = Settings(
        _env_file=None,
        upcloud_api_token="ucat_smoke_token_1234567890",
        upcloud_api_base_url="https://api.upcloud.example/1.3",
        telegram_bot_token="42:SMOKETOKEN",
        allowed_telegram_ids="111",
        admin_username="admin",
        admin_password_hash=SecretStr(hash_password(PASSWORD)),
        session_secret=SecretStr("x" * 40),
        allowed_hosts="testserver",
        database_url="sqlite+pysqlite://",
        dry_run=True,
        min_credits_required=0,
    )

    client = UpCloudClient(settings, transport=httpx.MockTransport(_handler))
    service = UpCloudService(settings, client, poll_interval=0)
    engine = create_db_engine("sqlite+pysqlite://")
    init_db(engine)
    app = build_web_app(settings, service=service, db=Database(create_session_factory(engine)))

    with TestClient(app, base_url="http://testserver", follow_redirects=False) as http:
        page = http.get("/login")
        token = CSRF_RE.search(page.text) if page.status_code == 200 else None
        if token is None:
            return _fail("login", f"status {page.status_code}")
        response = http.post(
            "/login",
            data={
                "username": "admin",
                "password": PASSWORD,
                "csrf_token": token.group(1),
                "next_path": "/",
            },
        )
        if response.status_code != 303:
            return _fail("login", f"status {response.status_code}")
        print("OK login")

        listing = http.get("/")
        if listing.status_code != 200 or "Belum ada VPS" not in listing.text:
            return _fail("daftar", "halaman daftar tidak tampil sebagaimana mestinya")
        print("OK daftar VPS (kosong, dari API)")

        form_page = http.get("/servers/new")
        if form_page.status_code != 200:
            return _fail("form buat", f"status {form_page.status_code}")
        form = form_page.text
        csrf = CSRF_RE.search(form).group(1)
        zone = re.search(r'<select class="select" id="zone"[^>]*>\s*<option value="([^"]+)"', form).group(1)
        plan = re.search(r'<select class="select mono" id="plan"[^>]*>\s*<option value="([^"]+)"', form).group(1)
        form_id = re.search(r'name="form_id" value="([^"]+)"', form).group(1)
        key = re.search(r'name="idempotency_key" value="([^"]+)"', form).group(1)
        print("OK form buat (zone/plan/template dari API)")

        estimate = http.post(
            "/servers/estimate",
            data={
                "csrf_token": csrf,
                "zone": zone,
                "plan": plan,
                "template_uuid": TEMPLATE_UUID,
                "storage_size_gb": "25",
            },
            headers={"HX-Request": "true"},
        )
        if estimate.status_code != 200 or "USD" not in estimate.text:
            return _fail("estimasi", "ringkasan biaya tidak berisi angka")
        print("OK estimasi biaya")

        created = http.post(
            "/servers",
            data={
                "csrf_token": csrf,
                "form_id": form_id,
                "idempotency_key": key,
                "zone": zone,
                "plan": plan,
                "template_uuid": TEMPLATE_UUID,
                "hostname": "smoke-1.example.com",
                "storage_size_gb": "25",
                "login_mode": "password",
                "ssh_public_keys": "",
            },
        )
        if created.status_code not in (200, 303):
            return _fail("buat VPS", f"status {created.status_code}")

        job_html = created.text if created.status_code == 200 else ""
        if not job_html:
            location = created.headers.get("location", "")
            for _ in range(25):
                job_html = http.get(location).text
                if "VPS siap" in job_html or "Gagal" in job_html:
                    break
                time.sleep(0.2)
        if "VPS siap" not in job_html:
            return _fail("progres", "tahap tidak pernah selesai")
        if "Password sementara" not in job_html:
            return _fail("progres", "password sekali tampil tidak muncul")
        print("OK buat VPS DRY_RUN sampai started + password sekali tampil")

        logs = http.get("/logs")
        if logs.status_code != 200 or "Buat VPS" not in logs.text:
            return _fail("log", "aktivitas pembuatan tidak tercatat")
        print("OK log aktivitas")

        settings_page = http.get("/settings")
        if settings_page.status_code != 200 or "USD" not in settings_page.text:
            return _fail("pengaturan", "saldo tidak tampil")
        if settings.upcloud_api_token.get_secret_value() in settings_page.text:
            return _fail("pengaturan", "token muncul di HTML")
        print("OK pengaturan tanpa membocorkan token")

        health = http.get("/healthz")
        if health.status_code != 200 or health.json().get("dry_run") is not True:
            return _fail("healthz", "status tidak sesuai")
        print("OK healthz")

    print("\nSEMUA LANGKAH OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
