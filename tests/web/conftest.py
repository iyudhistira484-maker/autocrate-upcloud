"""Fixture test dashboard web: app nyata + service dry-run dengan API palsu."""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pydantic import SecretStr

from app.core.config import Settings
from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.session import Database
from app.upcloud.service import UpCloudService
from app.web.app import build_web_app
from app.web.security import hash_password
from tests.conftest import load_fixture

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
PASSWORD = "rahasia-uji-123"


@pytest.fixture
def web_settings(settings) -> Settings:
    return settings.model_copy(
        update={
            "admin_username": "admin",
            "admin_password_hash": SecretStr(hash_password(PASSWORD)),
            "session_secret": SecretStr("x" * 40),
            "login_rate_limit_attempts": 3,
            "login_rate_limit_window_seconds": 60,
            "allowed_hosts": "testserver",
            "database_url": "sqlite+pysqlite://",
            "telegram_bot_token": SecretStr("42:TESTTOKEN"),
            "allowed_telegram_ids": "111",
        }
    )


@pytest.fixture
def web_db() -> Database:
    engine = create_db_engine("sqlite+pysqlite://")
    init_db(engine)
    return Database(create_session_factory(engine))


@pytest.fixture
def web_fake_client(fake_client):
    fake_client.on("GET", "/account", load_fixture("account.json"))
    fake_client.on("GET", "/zone", load_fixture("zones.json"))
    fake_client.on("GET", "/plan", load_fixture("plans.json"))
    fake_client.on("GET", "/storage/template", load_fixture("templates.json"))
    fake_client.on("GET", "/price", load_fixture("prices.json"))
    fake_client.on("GET", "/server", load_fixture("servers.json"))
    fake_client.on("GET", "/server/00a1b2c3-d4e5-4f60-8a7b-0123456789ab", load_fixture("server_detail.json"))
    fake_client.on("GET", "/storage", load_fixture("storages.json"))
    return fake_client


@pytest.fixture
def web_service(web_settings, web_fake_client) -> UpCloudService:
    return UpCloudService(web_settings, web_fake_client, poll_interval=0)


@pytest.fixture
def web_app(web_settings, web_service, web_db):
    return build_web_app(web_settings, service=web_service, db=web_db)


@pytest.fixture
def anon_client(web_app) -> TestClient:
    with TestClient(web_app, base_url="http://testserver", follow_redirects=False) as client:
        yield client


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    """Client yang sudah login sebagai admin."""
    page = anon_client.get("/login")
    token = _csrf(page.text)
    response = anon_client.post(
        "/login",
        data={"username": "admin", "password": PASSWORD, "csrf_token": token, "next_path": "/"},
    )
    assert response.status_code == 303, response.text[:500]
    return anon_client


def _csrf(html: str) -> str:
    match = CSRF_RE.search(html)
    assert match is not None, "token CSRF tidak ditemukan pada halaman"
    return match.group(1)


def page_csrf(client: TestClient, path: str = "/") -> str:
    response = client.get(path)
    assert response.status_code == 200, response.text[:400]
    return _csrf(response.text)


def form_value(html: str, name: str) -> str:
    match = re.search(rf'name="{name}" value="([^"]*)"', html)
    assert match is not None, f"input {name} tidak ditemukan"
    return match.group(1)


def create_payload(client: TestClient, **overrides: Any) -> dict[str, str]:
    """Payload form Buat VPS yang valid, diambil dari halaman nyata."""
    html = client.get("/servers/new").text
    payload = {
        "csrf_token": _csrf(html),
        "form_id": form_value(html, "form_id"),
        "idempotency_key": form_value(html, "idempotency_key"),
        "zone": "fi-hel1",
        "plan": "1xCPU-1GB",
        "template_uuid": re.search(
            r'<select class="select" id="template_uuid"[^>]*>\s*<option value="([^"]+)"', html
        ).group(1),
        "hostname": "uji-1.example.com",
        "storage_size_gb": "25",
        "login_mode": "password",
        "ssh_public_keys": "",
    }
    payload.update(overrides)
    return payload
