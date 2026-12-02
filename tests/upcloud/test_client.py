"""Test transport `UpCloudClient` memakai respx (tanpa jaringan)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.errors import (
    UpCloudAuthError,
    UpCloudBadRequestError,
    UpCloudConflictError,
    UpCloudNotFoundError,
    UpCloudPaymentError,
    UpCloudUnavailableError,
)
from app.upcloud.client import UpCloudClient
from tests.conftest import BASE_URL, TEST_TOKEN, load_fixture


def make_client(settings: Settings, delays: list[float]) -> UpCloudClient:
    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    return UpCloudClient(settings, sleep=fake_sleep)


@respx.mock
async def test_get_mengirim_header_bearer(settings: Settings) -> None:
    route = respx.get(f"{BASE_URL}/account").mock(
        return_value=httpx.Response(200, json=load_fixture("account.json"))
    )
    client = UpCloudClient(settings)
    try:
        payload = await client.get("/account")
    finally:
        await client.aclose()

    assert payload["account"]["username"] == "contoh-user"
    request = route.calls[0].request
    assert request.headers["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert request.headers["Accept"] == "application/json"


@respx.mock
async def test_tanpa_token_gagal_sebelum_request(settings: Settings) -> None:
    no_token = settings.model_copy(update={"upcloud_api_token": type(settings.upcloud_api_token)("")})
    route = respx.get(f"{BASE_URL}/account").mock(return_value=httpx.Response(200, json={}))
    client = UpCloudClient(no_token)
    try:
        with pytest.raises(UpCloudAuthError):
            await client.get("/account")
    finally:
        await client.aclose()
    assert not route.called


@respx.mock
async def test_401_dipetakan_ke_auth_error(settings: Settings) -> None:
    respx.get(f"{BASE_URL}/server").mock(
        return_value=httpx.Response(
            401,
            json={"error": {"error_code": "AUTHENTICATION_FAILED", "error_message": "Authentication failed"}},
        )
    )
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudAuthError) as excinfo:
            await client.get("/server")
    finally:
        await client.aclose()
    assert excinfo.value.status_code == 401
    assert "UPCLOUD_API_TOKEN" in (excinfo.value.detail or "")


@respx.mock
async def test_402_dipetakan_ke_payment_error(settings: Settings) -> None:
    respx.post(f"{BASE_URL}/server").mock(
        return_value=httpx.Response(402, json={"error": {"error_code": "INSUFFICIENT_CREDITS"}})
    )
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudPaymentError):
            await client.post("/server", json={"server": {}})
    finally:
        await client.aclose()


@respx.mock
async def test_409_dipetakan_ke_conflict(settings: Settings) -> None:
    respx.post(f"{BASE_URL}/server/abc/start").mock(
        return_value=httpx.Response(409, json={"error": {"error_code": "SERVER_STATE_ILLEGAL"}})
    )
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudConflictError):
            await client.post("/server/abc/start", json={"server": {}})
    finally:
        await client.aclose()


@respx.mock
async def test_404_dan_400_dipetakan(settings: Settings) -> None:
    respx.get(f"{BASE_URL}/server/unknown").mock(
        return_value=httpx.Response(404, json={"error": {"error_code": "SERVER_NOT_FOUND"}})
    )
    respx.get(f"{BASE_URL}/plan").mock(
        return_value=httpx.Response(400, json={"error": {"error_code": "INVALID_REQUEST"}})
    )
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudNotFoundError):
            await client.get("/server/unknown")
        with pytest.raises(UpCloudBadRequestError):
            await client.get("/plan")
    finally:
        await client.aclose()


# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------
@respx.mock
async def test_get_diulang_pada_5xx_lalu_berhasil(settings: Settings) -> None:
    delays: list[float] = []
    route = respx.get(f"{BASE_URL}/zone")
    route.side_effect = [
        httpx.Response(503, json={"error": {"error_code": "SERVICE_UNAVAILABLE"}}),
        httpx.Response(200, json=load_fixture("zones.json")),
    ]
    client = make_client(settings, delays)
    try:
        payload = await client.get("/zone")
    finally:
        await client.aclose()

    assert len(payload["zones"]["zone"]) == 4
    assert route.call_count == 2
    assert len(delays) == 1
    assert delays[0] > 0


@respx.mock
async def test_get_diulang_pada_timeout(settings: Settings) -> None:
    delays: list[float] = []
    route = respx.get(f"{BASE_URL}/plan")
    route.side_effect = [
        httpx.ConnectTimeout("timeout"),
        httpx.Response(200, json=load_fixture("plans.json")),
    ]
    client = make_client(settings, delays)
    try:
        payload = await client.get("/plan")
    finally:
        await client.aclose()

    assert payload["plans"]["plan"]
    assert route.call_count == 2


@respx.mock
async def test_retry_berhenti_setelah_batas_percobaan(settings: Settings) -> None:
    delays: list[float] = []
    route = respx.get(f"{BASE_URL}/zone").mock(return_value=httpx.Response(503, json={}))
    client = make_client(settings, delays)
    try:
        with pytest.raises(UpCloudUnavailableError):
            await client.get("/zone")
    finally:
        await client.aclose()

    assert route.call_count == settings.upcloud_max_retries + 1
    assert len(delays) == settings.upcloud_max_retries
    # Backoff naik secara eksponensial (dengan jitter, jadi cukup cek urutan).
    assert delays[1] > delays[0]


@respx.mock
async def test_429_memperpanjang_backoff(settings: Settings) -> None:
    delays: list[float] = []
    route = respx.get(f"{BASE_URL}/zone")
    route.side_effect = [
        httpx.Response(429, json={"error": {"error_code": "TOO_MANY_REQUESTS"}}),
        httpx.Response(200, json=load_fixture("zones.json")),
    ]
    client = make_client(settings, delays)
    try:
        await client.get("/zone")
    finally:
        await client.aclose()

    # base 0.01, jitter maks 25%, dikali 2 untuk 429 → minimal 0.02.
    assert delays[0] >= 0.02


@respx.mock
async def test_post_tidak_pernah_diulang(settings: Settings) -> None:
    route = respx.post(f"{BASE_URL}/server").mock(return_value=httpx.Response(503, json={}))
    delays: list[float] = []
    client = make_client(settings, delays)
    try:
        with pytest.raises(UpCloudUnavailableError):
            await client.post("/server", json={"server": {"title": "x"}})
    finally:
        await client.aclose()

    assert route.call_count == 1
    assert delays == []


@respx.mock
async def test_delete_default_tanpa_retry(settings: Settings) -> None:
    route = respx.delete(f"{BASE_URL}/server/abc").mock(return_value=httpx.Response(503, json={}))
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudUnavailableError):
            await client.delete("/server/abc")
    finally:
        await client.aclose()
    assert route.call_count == 1


@respx.mock
async def test_retry_dinonaktifkan_per_request(settings: Settings) -> None:
    route = respx.get(f"{BASE_URL}/zone").mock(return_value=httpx.Response(503, json={}))
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudUnavailableError):
            await client.get("/zone", retry=False)
    finally:
        await client.aclose()
    assert route.call_count == 1


# ---------------------------------------------------------------------------
# Body & edge cases
# ---------------------------------------------------------------------------
@respx.mock
async def test_204_mengembalikan_dict_kosong(settings: Settings) -> None:
    respx.delete(f"{BASE_URL}/server/abc").mock(return_value=httpx.Response(204))
    client = UpCloudClient(settings)
    try:
        assert await client.delete("/server/abc") == {}
    finally:
        await client.aclose()


@respx.mock
async def test_json_rusak_menjadi_unavailable(settings: Settings) -> None:
    respx.get(f"{BASE_URL}/zone").mock(return_value=httpx.Response(200, content=b"<html>bukan json"))
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudUnavailableError) as excinfo:
            await client.get("/zone")
    finally:
        await client.aclose()
    assert excinfo.value.error_code == "INVALID_JSON"


@respx.mock
async def test_paginasi_menggabungkan_halaman(settings: Settings) -> None:
    first = {"servers": {"server": [{"uuid": f"0000000{i}-0000-4000-8000-00000000000{i}"} for i in range(100)]}}
    second = {"servers": {"server": [{"uuid": "00ff0000-0000-4000-8000-000000000001"}]}}
    route = respx.get(f"{BASE_URL}/server")
    route.side_effect = [httpx.Response(200, json=first), httpx.Response(200, json=second)]
    client = UpCloudClient(settings)
    try:
        items = await client.iter_all_pages("server", "servers", "server", paginated=True)
    finally:
        await client.aclose()

    assert len(items) == 101
    assert route.call_count == 2
    second_request = route.calls[1].request
    assert "offset=100" in str(second_request.url)


@respx.mock
async def test_paginasi_berhenti_pada_halaman_kosong(settings: Settings) -> None:
    route = respx.get(f"{BASE_URL}/server").mock(
        return_value=httpx.Response(200, json={"servers": {"server": []}})
    )
    client = UpCloudClient(settings)
    try:
        items = await client.iter_all_pages("server", "servers", "server", paginated=True)
    finally:
        await client.aclose()
    assert items == []
    assert route.call_count == 1


@respx.mock
async def test_path_tanpa_slash_dinormalisasi(settings: Settings) -> None:
    route = respx.get(f"{BASE_URL}/zone").mock(return_value=httpx.Response(200, json=load_fixture("zones.json")))
    client = UpCloudClient(settings)
    try:
        await client.get("zone")
    finally:
        await client.aclose()
    assert route.call_count == 1


@respx.mock
async def test_token_tidak_muncul_pada_pesan_error(settings: Settings) -> None:
    respx.get(f"{BASE_URL}/server").mock(
        return_value=httpx.Response(401, json={"error": {"error_code": "AUTHENTICATION_FAILED"}})
    )
    client = UpCloudClient(settings)
    try:
        with pytest.raises(UpCloudAuthError) as excinfo:
            await client.get("/server")
    finally:
        await client.aclose()
    error = excinfo.value
    message = " ".join(filter(None, [error.message, error.detail, str(error)]))
    assert TEST_TOKEN not in message


@respx.mock
async def test_daftar_referensi_tidak_dikirimi_limit_offset(settings: Settings) -> None:
    """`/zone` dan `/plan` tidak mendukung `limit`/`offset`.

    UpCloud menjawab 404 NOT_FOUND untuk parameter asing di endpoint ini, dan
    itulah yang membuat wizard tidak bisa memuat zone/plan sama sekali.
    """
    zone_route = respx.get(f"{BASE_URL}/zone").mock(
        return_value=httpx.Response(200, json={"zones": {"zone": [{"id": "fi-hel1", "public": "yes"}]}})
    )
    plan_route = respx.get(f"{BASE_URL}/plan").mock(
        return_value=httpx.Response(200, json={"plans": {"plan": [{"name": "1xCPU-1GB"}]}})
    )
    client = UpCloudClient(settings)
    try:
        await client.iter_all_pages("zone", "zones", "zone")
        await client.iter_all_pages("plan", "plans", "plan")
    finally:
        await client.aclose()

    for route in (zone_route, plan_route):
        assert route.call_count == 1
        url = str(route.calls[0].request.url)
        assert "limit" not in url and "offset" not in url, url
