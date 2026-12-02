"""Fixture bersama untuk seluruh test.

Prinsip: test tidak boleh menyentuh jaringan. Semua respons HTTP dipalsukan
lewat `respx`, dan service-level test memakai `FakeClient` di bawah.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import Settings
from app.upcloud.client import UpCloudClient

FIXTURES = Path(__file__).parent / "fixtures" / "api"
BASE_URL = "https://api.upcloud.com/1.3"
TEST_TOKEN = "ucat_testtoken000000000000000000000000"


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        upcloud_api_token=TEST_TOKEN,
        upcloud_api_base_url=BASE_URL,
        upcloud_timeout_seconds=5,
        upcloud_max_retries=2,
        upcloud_backoff_base_seconds=0.01,
        upcloud_cache_ttl_seconds=3600,
        dry_run=True,
        max_servers=5,
        min_credits_required=5,
        max_monthly_cost=0,
        server_state_timeout_seconds=30,
        session_secret="x" * 40,
        admin_password_hash="$argon2id$v=19$m=65536,t=3,p=4$abc$def",
        public_base_url="http://localhost:8000",
        login_rate_limit_attempts=3,
        login_rate_limit_window_seconds=60,
    )


@pytest.fixture
def settings_dry_run_off(settings: Settings) -> Settings:
    return settings.model_copy(update={"dry_run": False})


@pytest.fixture
def client(settings: Settings) -> UpCloudClient:
    return UpCloudClient(settings)


@pytest.fixture
def sleep_recorder() -> tuple[Callable[[float], Any], list[float]]:
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    return fake_sleep, delays


@pytest.fixture
def mock_api(respx_mock):
    """Router respx dengan data fixture untuk semua endpoint GET yang dipakai.

    Mengembalikan helper agar test dapat menimpa endpoint tertentu.
    """

    def json_route(method: str, path: str, payload: Any, status: int = 200):
        return respx_mock.route(method=method, url=f"{BASE_URL}{path}").mock(
            return_value=httpx.Response(status, json=payload)
        )

    json_route("GET", "/account", load_fixture("account.json"))
    json_route("GET", "/zone", load_fixture("zones.json"))
    json_route("GET", "/plan", load_fixture("plans.json"))
    json_route("GET", "/storage/template", load_fixture("templates.json"))
    json_route("GET", "/price", load_fixture("prices.json"))
    json_route("GET", "/storage", load_fixture("storages.json"))
    json_route("GET", "/server", load_fixture("servers.json"))
    return json_route


def query_params(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(urlparse(str(request.url)).query)


class FakeClient:
    """Pengganti `UpCloudClient` untuk test service (tanpa transport HTTP).

    Path dinormalisasi seperti `UpCloudClient` (selalu berawalan "/") supaya
    service boleh memanggil "plan" maupun "/plan".
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.responses: dict[tuple[str, str], Any] = {}
        self.raises: dict[tuple[str, str], Exception] = {}
        self.pages: dict[str, list[list[dict[str, Any]]]] = {}

    @staticmethod
    def _norm(path: str) -> str:
        return path if path.startswith("/") else f"/{path}"

    def on(self, method: str, path: str, payload: Any) -> "FakeClient":
        self.responses[(method.upper(), self._norm(path))] = payload
        return self

    def fail(self, method: str, path: str, error: Exception) -> "FakeClient":
        self.raises[(method.upper(), self._norm(path))] = error
        return self

    async def get(self, path: str, *, params: Any = None, retry: bool = True) -> dict[str, Any]:
        path = self._norm(path)
        self.calls.append(("GET", path, params))
        if ("GET", path) in self.raises:
            raise self.raises[("GET", path)]
        if ("GET", path) in self.responses:
            return self.responses[("GET", path)]
        raise AssertionError(f"FakeClient: GET {path} tidak disiapkan")

    async def post(self, path: str, *, json: Any = None, retry: bool = False) -> dict[str, Any]:
        path = self._norm(path)
        self.calls.append(("POST", path, json))
        if ("POST", path) in self.raises:
            raise self.raises[("POST", path)]
        if ("POST", path) in self.responses:
            return self.responses[("POST", path)]
        raise AssertionError(f"FakeClient: POST {path} tidak disiapkan")

    async def put(self, path: str, *, json: Any = None, retry: bool = False) -> dict[str, Any]:
        path = self._norm(path)
        self.calls.append(("PUT", path, json))
        raise AssertionError(f"FakeClient: PUT {path} tidak disiapkan")

    async def delete(self, path: str, *, params: Any = None, retry: bool = False) -> dict[str, Any]:
        path = self._norm(path)
        self.calls.append(("DELETE", path, params))
        if ("DELETE", path) in self.raises:
            raise self.raises[("DELETE", path)]
        return {}

    async def iter_all_pages(
        self,
        path: str,
        collection_key: str,
        item_key: str,
        *,
        params: Any = None,
        paginated: bool = False,
    ) -> list[dict[str, Any]]:
        path = self._norm(path)
        self.calls.append(("GET*", path, {"params": params, "paginated": paginated}))
        if ("GET", path) in self.raises:
            raise self.raises[("GET", path)]
        if path in self.pages:
            return [item for page in self.pages[path] for item in page]
        if ("GET", path) in self.responses:
            payload = self.responses[("GET", path)]
            collection = payload.get(collection_key, {})
            return collection.get(item_key, [])
        raise AssertionError(f"FakeClient: halaman {path} tidak disiapkan")

    def write_calls(self) -> list[tuple[str, str, Any]]:
        return [call for call in self.calls if call[0] in {"POST", "PUT", "DELETE"}]


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def service(settings: Settings, fake_client: FakeClient):
    from app.upcloud.service import UpCloudService

    return UpCloudService(settings, fake_client, sleep=_no_sleep, poll_interval=0)


@pytest.fixture
def service_live(settings_dry_run_off: Settings, fake_client: FakeClient):
    from app.upcloud.service import UpCloudService

    return UpCloudService(settings_dry_run_off, fake_client, sleep=_no_sleep, poll_interval=0)


async def _no_sleep(_delay: float) -> None:
    return None
