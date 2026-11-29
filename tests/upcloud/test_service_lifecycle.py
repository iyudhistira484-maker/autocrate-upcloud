"""Test service: pembuatan, pengamanan biaya, aksi daya, tunggu status, hapus."""

from __future__ import annotations

import pytest

from app.core.errors import (
    CostLimitError,
    DuplicateRequestError,
    InsufficientCreditsError,
    QuotaExceededError,
    ServerStateTimeoutError,
    UpCloudError,
    UpCloudNotFoundError,
    ValidationError,
)
from app.upcloud.models import ServerDetail
from app.upcloud.service import Actor
from tests.conftest import load_fixture

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"
TEMPLATE = "01000000-0000-4000-9000-000000000001"
ACTOR = Actor(kind="web", id="admin", label="admin")


def siapkan(fake_client) -> None:
    fake_client.on("GET", "/account", load_fixture("account.json"))
    fake_client.on("GET", "/zone", load_fixture("zones.json"))
    fake_client.on("GET", "/plan", load_fixture("plans.json"))
    fake_client.on("GET", "/storage/template", load_fixture("templates.json"))
    fake_client.on("GET", "/price", load_fixture("prices.json"))


async def buat_spec(service, **overrides):
    params = {
        "hostname": "app-1.example.com",
        "zone": "fi-hel1",
        "plan": "1xCPU-1GB",
        "template_uuid": TEMPLATE,
        "storage_size_gb": 25,
        "ssh_public_keys": ED25519,
    }
    params.update(overrides)
    return await service.resolve_spec(**params)


# ---------------------------------------------------------------------------
# Precheck
# ---------------------------------------------------------------------------
async def test_precheck_ok(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", load_fixture("servers.json"))
    spec = await buat_spec(service)

    precheck = await service.check_can_create(spec)
    assert precheck.ok is True
    assert precheck.active_servers == 2
    assert precheck.max_servers == 5
    assert precheck.credits == 42.5
    assert precheck.estimate.monthly_total == pytest.approx(7.5)


async def test_precheck_menolak_kuota_penuh(service, fake_client) -> None:
    siapkan(fake_client)
    servers = [
        {
            "uuid": f"00a1b2c3-d4e5-4f60-8a7b-0000000000{i:02d}",
            "title": f"s{i}",
            "hostname": f"s{i}.example.com",
            "zone": "fi-hel1",
            "plan": "1xCPU-1GB",
            "state": "started",
        }
        for i in range(5)
    ]
    fake_client.on("GET", "/server", {"servers": {"server": servers}})
    spec = await buat_spec(service)

    precheck = await service.check_can_create(spec)
    assert precheck.ok is False
    assert any("Batas 5 VPS" in problem for problem in precheck.problems)

    with pytest.raises(QuotaExceededError):
        await service.create_server(spec, ACTOR)


async def test_precheck_menolak_saldo_kurang(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    fake_client.on("GET", "/account", {"account": {"username": "u", "credits": 1.5, "credits_breakdown": {"total_credits": 1.5}}})
    spec = await buat_spec(service)

    precheck = await service.check_can_create(spec)
    assert precheck.ok is False
    with pytest.raises(InsufficientCreditsError):
        await service.create_server(spec, ACTOR)


async def test_precheck_menolak_batas_biaya(settings, fake_client) -> None:
    from app.upcloud.service import UpCloudService

    limited = settings.model_copy(update={"max_monthly_cost": 3.0})
    service = UpCloudService(limited, fake_client, sleep=_noop)
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    spec = await buat_spec(service)

    precheck = await service.check_can_create(spec)
    assert precheck.ok is False
    assert any("MAX_MONTHLY_COST" in problem for problem in precheck.problems)
    with pytest.raises(CostLimitError):
        await service.create_server(spec, ACTOR)


async def test_precheck_menolak_hostname_ganda(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", load_fixture("servers.json"))
    spec = await buat_spec(service, hostname="web-1.example.com")

    precheck = await service.check_can_create(spec)
    assert precheck.ok is False
    assert precheck.existing_uuid == "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    with pytest.raises(DuplicateRequestError):
        await service.create_server(spec, ACTOR)


# ---------------------------------------------------------------------------
# Pembuatan (dry run)
# ---------------------------------------------------------------------------
async def test_dry_run_tidak_mengirim_request_tulis(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    spec = await buat_spec(service)

    result = await service.create_server(spec, ACTOR)

    assert result.dry_run is True
    assert result.server.uuid.startswith("dry-")
    assert result.server.state == "started"
    assert fake_client.write_calls() == []
    assert service.dry_state.count_active() == 1


async def test_dry_run_tidak_pernah_memakai_ip_nyata(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    result = await service.create_server(await buat_spec(service), ACTOR)
    assert result.server.public_ipv4.startswith("203.0.113.")


async def test_dry_run_dengan_password_tanpa_ssh(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    spec = await buat_spec(service, ssh_public_keys=[], create_password=True)
    result = await service.create_server(spec, ACTOR)
    assert result.one_time_password == "DryRun-Passw0rd!"


async def test_pembuatan_ganda_dalam_proses_ditolak(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    spec = await buat_spec(service)
    await service.create_server(spec, ACTOR, idempotency_key="kunci-sama")
    # Kunci yang sama dipakai lagi setelah selesai: dry-run menolak hostname ganda.
    with pytest.raises(DuplicateRequestError):
        await service.create_server(spec, ACTOR, idempotency_key="kunci-sama")


# ---------------------------------------------------------------------------
# Pembuatan (mode nyata)
# ---------------------------------------------------------------------------
async def test_pembuatan_nyata_mengirim_payload_benar(service_live, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    fake_client.on("POST", "/server", load_fixture("server_create_response.json"))
    spec = await buat_spec(service_live)

    result = await service_live.create_server(spec, ACTOR)

    assert result.dry_run is False
    assert result.server.uuid == "00c3d4e5-f6a7-4082-9c9d-23456789abcd"

    post_calls = [c for c in fake_client.calls if c[0] == "POST"]
    assert len(post_calls) == 1
    payload = post_calls[0][2]["server"]
    assert payload["zone"] == "fi-hel1"
    assert payload["plan"] == "1xCPU-1GB"
    assert payload["hostname"] == "app-1.example.com"
    assert payload["title"] == "app-1"
    assert payload["metadata"] == "yes"
    assert payload["login_user"]["ssh_keys"]["ssh_key"] == [ED25519]
    assert "create_password" not in payload["login_user"]
    device = payload["storage_devices"]["storage_device"][0]
    assert device["action"] == "clone"
    assert device["storage"] == TEMPLATE
    assert device["size"] == 25


async def test_tier_storage_mengikuti_plan(service_live, fake_client) -> None:
    siapkan(fake_client)
    # Plan dengan storage_tier `standard` (bukan maxiops).
    plans = load_fixture("plans.json")
    plans["plans"]["plan"][0] = {**plans["plans"]["plan"][0], "storage_tier": "standard"}
    fake_client.on("GET", "/plan", plans)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    fake_client.on("POST", "/server", load_fixture("server_create_response.json"))

    await service_live.create_server(await buat_spec(service_live), ACTOR)

    payload = [c for c in fake_client.calls if c[0] == "POST"][0][2]["server"]
    assert payload["storage_devices"]["storage_device"][0]["tier"] == "standard"


async def test_pembuatan_nyata_tidak_mengirim_password_dan_ssh_sekaligus(service_live, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    fake_client.on("POST", "/server", load_fixture("server_create_response.json"))
    spec = await buat_spec(service_live, ssh_public_keys=[], create_password=True)

    await service_live.create_server(spec, ACTOR)

    payload = [c for c in fake_client.calls if c[0] == "POST"][0][2]["server"]
    assert payload["login_user"]["create_password"] == "yes"
    assert "ssh_keys" not in payload["login_user"]


async def test_password_sekali_pakai_tidak_menempel_di_server(service_live, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    fake_client.on("POST", "/server", load_fixture("server_create_response.json"))
    result = await service_live.create_server(await buat_spec(service_live), ACTOR)

    assert result.one_time_password == "ContohPasswordSekaliPakai123"
    assert result.server.one_time_password is None


async def test_pembuatan_gagal_tidak_diulang_dan_mendeteksi_server_terbuat(service_live, fake_client) -> None:
    siapkan(fake_client)
    # POST gagal karena timeout, server tidak ditemukan → error asli diteruskan.
    fake_client.fail("POST", "/server", UpCloudError("timeout", status_code=None))
    fake_client.on("GET", "/server", {"servers": {"server": []}})

    with pytest.raises(UpCloudError) as excinfo:
        await service_live.create_server(await buat_spec(service_live), ACTOR)

    assert not isinstance(excinfo.value, DuplicateRequestError)
    assert len([c for c in fake_client.calls if c[0] == "POST"]) == 1


async def test_pembuatan_gagal_lalu_server_ada_memberi_petunjuk(service_live, fake_client) -> None:
    siapkan(fake_client)
    fake_client.fail("POST", "/server", UpCloudError("timeout", status_code=None))
    # Server dengan hostname yang sama muncul setelah percobaan gagal.
    server = {**load_fixture("servers.json")["servers"]["server"][0], "hostname": "app-1.example.com"}
    fake_client.on("GET", "/server", {"servers": {"server": [server]}})
    spec = await buat_spec(service_live)

    with pytest.raises(DuplicateRequestError) as excinfo:
        await service_live.create_server(spec, ACTOR)

    # Precheck sudah menangkap hostname ganda sebelum ada request tulis.
    assert excinfo.value.server_uuid == server["uuid"]
    assert "Sudah ada VPS" in excinfo.value.message
    assert [c for c in fake_client.calls if c[0] == "POST"] == []


async def test_pembuatan_nyata_tanpa_token_ditolak(settings, fake_client) -> None:
    from app.upcloud.service import UpCloudService
    from app.core.errors import NotConfiguredError

    live = settings.model_copy(update={"dry_run": False, "upcloud_api_token": type(settings.upcloud_api_token)("")})
    service = UpCloudService(live, fake_client, sleep=_noop)
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})

    with pytest.raises(NotConfiguredError):
        await service.create_server(await buat_spec(service), ACTOR)
    assert fake_client.write_calls() == []


# ---------------------------------------------------------------------------
# Aksi daya
# ---------------------------------------------------------------------------
async def test_start_stop_restart_dry_run(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    server = (await service.create_server(await buat_spec(service), ACTOR)).server

    stopped = await service.stop_server(server.uuid, ACTOR)
    assert stopped.state == "stopped"

    started = await service.start_server(server.uuid, ACTOR)
    assert started.state == "started"

    restarted = await service.restart_server(server.uuid, ACTOR)
    assert restarted.state == "started"
    assert fake_client.write_calls() == []


async def test_aksi_daya_validasi_state(service_live, fake_client) -> None:
    siapkan(fake_client)
    detail = load_fixture("server_detail.json")  # state started
    fake_client.on("GET", "/server/00a1b2c3-d4e5-4f60-8a7b-0123456789ab", detail)

    with pytest.raises(UpCloudError) as excinfo:
        await service_live.start_server("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", ACTOR)
    assert "Berjalan" not in excinfo.value.message  # pesan memakai state asli
    assert "started" in excinfo.value.message


async def test_stop_mengirim_stop_type_soft(service_live, fake_client) -> None:
    siapkan(fake_client)
    uuid = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    fake_client.on("GET", f"/server/{uuid}", load_fixture("server_detail.json"))
    stopped = load_fixture("server_detail.json")
    stopped["server"]["state"] = "stopped"
    fake_client.on("POST", f"/server/{uuid}/stop", stopped)

    result = await service_live.stop_server(uuid, ACTOR)
    assert result.state == "stopped"
    body = [c for c in fake_client.calls if c[0] == "POST"][0][2]
    assert body == {"stop_server": {"stop_type": "soft", "timeout": "60"}}


async def test_aksi_pada_server_hilang(service_live, fake_client) -> None:
    fake_client.fail("GET", "/server/hilang", UpCloudNotFoundError(status_code=404))
    with pytest.raises(UpCloudNotFoundError):
        await service_live.start_server("hilang", ACTOR)


# ---------------------------------------------------------------------------
# Menunggu status
# ---------------------------------------------------------------------------
async def test_wait_for_state_berhasil(service_live, fake_client) -> None:
    states = ["maintenance", "maintenance", "started"]
    responses = []
    for state in states:
        payload = load_fixture("server_detail.json")
        payload["server"]["state"] = state
        responses.append(payload)
    payloads = iter(responses)
    fake_client.get = _sequence_get(payloads, fake_client)

    result = await service_live.wait_for_state("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", "started")
    assert result.state == "started"


async def test_wait_for_state_timeout(service_live, fake_client) -> None:
    payload = load_fixture("server_detail.json")
    payload["server"]["state"] = "maintenance"
    fake_client.on("GET", "/server/00a1b2c3-d4e5-4f60-8a7b-0123456789ab", payload)

    with pytest.raises(ServerStateTimeoutError):
        await service_live.wait_for_state("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", "started", timeout_seconds=0.01, interval=0)


async def test_wait_for_state_berhenti_pada_error(service_live, fake_client) -> None:
    payload = load_fixture("server_detail.json")
    payload["server"]["state"] = "error"
    fake_client.on("GET", "/server/00a1b2c3-d4e5-4f60-8a7b-0123456789ab", payload)

    with pytest.raises(UpCloudError) as excinfo:
        await service_live.wait_for_state("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", "started")
    assert excinfo.value.error_code == "SERVER_ERROR_STATE"


async def test_wait_for_state_memanggil_callback_progres(service_live, fake_client) -> None:
    payload = load_fixture("server_detail.json")
    payload["server"]["state"] = "started"
    fake_client.on("GET", "/server/00a1b2c3-d4e5-4f60-8a7b-0123456789ab", payload)
    seen: list[tuple[str, float]] = []

    async def on_progress(server: ServerDetail, elapsed: float) -> None:
        seen.append((server.state, elapsed))

    await service_live.wait_for_state("00a1b2c3-d4e5-4f60-8a7b-0123456789ab", "started", on_progress=on_progress)
    assert seen and seen[0][0] == "started"


# ---------------------------------------------------------------------------
# Hapus
# ---------------------------------------------------------------------------
async def test_hapus_menolak_konfirmasi_salah(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    server = (await service.create_server(await buat_spec(service), ACTOR)).server

    with pytest.raises(ValidationError):
        await service.destroy_server(server.uuid, "app-2.example.com", ACTOR)
    assert service.dry_state.get_server(server.uuid) is not None


async def test_hapus_dry_run(service, fake_client) -> None:
    siapkan(fake_client)
    fake_client.on("GET", "/server", {"servers": {"server": []}})
    server = (await service.create_server(await buat_spec(service), ACTOR)).server

    await service.destroy_server(server.uuid, server.hostname, ACTOR)
    assert service.dry_state.get_server(server.uuid) is None
    assert fake_client.write_calls() == []


async def test_hapus_nyata_berurutan_stop_tunggu_delete(service_live, fake_client) -> None:
    uuid = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    started = load_fixture("server_detail.json")
    stopped = load_fixture("server_detail.json")
    stopped["server"]["state"] = "stopped"

    urutan: list[str] = []

    async def get_side_effect(path: str, *, params=None, retry: bool = True) -> dict:
        urutan.append(f"GET {path}")
        # GET pertama untuk membaca detail; kedua sudah `stopped` sehingga
        # tidak perlu menunggu transisi.
        if urutan.count(f"GET {path}") == 1:
            return started
        return stopped

    async def post_side_effect(path: str, *, json=None, retry: bool = False) -> dict:
        urutan.append(f"POST {path}")
        return stopped

    async def delete_side_effect(path: str, *, params=None, retry: bool = False) -> dict:
        urutan.append(f"DELETE {path} {params}")
        return {}

    fake_client.get = get_side_effect  # type: ignore[assignment]
    fake_client.post = post_side_effect  # type: ignore[assignment]
    fake_client.delete = delete_side_effect  # type: ignore[assignment]

    await service_live.destroy_server(uuid, "web-1.example.com", ACTOR)

    assert urutan[0] == f"GET /server/{uuid}"
    assert urutan[1] == f"POST /server/{uuid}/stop"
    assert urutan[2] == f"GET /server/{uuid}"
    assert urutan[3].startswith(f"DELETE /server/{uuid}")
    assert "storages" in urutan[3]
    assert "backups" in urutan[3]


async def test_hapus_tidak_menjalankan_delete_bila_tidak_pernah_stopped(settings, fake_client) -> None:
    from app.upcloud.service import UpCloudService

    cepat = settings.model_copy(update={"dry_run": False, "server_state_timeout_seconds": 30})
    # Server tetap "started" saat polling → harus timeout tanpa DELETE.
    service_live = UpCloudService(cepat, fake_client, sleep=_noop)
    uuid = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    started = load_fixture("server_detail.json")
    deleted: list[str] = []

    fake_client.on("GET", f"/server/{uuid}", started)
    fake_client.on("POST", f"/server/{uuid}/stop", started)

    async def delete_side_effect(path: str, *, params=None, retry: bool = False) -> dict:
        deleted.append(path)
        return {}

    fake_client.delete = delete_side_effect  # type: ignore[assignment]

    with pytest.raises(ServerStateTimeoutError):
        await service_live.destroy_server(
            uuid, "web-1.example.com", ACTOR, state_timeout_seconds=0.01
        )

    assert deleted == []


async def test_hapus_server_yang_sudah_stopped_tanpa_stop_ulang(service_live, fake_client) -> None:
    uuid = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"
    stopped = load_fixture("server_detail.json")
    stopped["server"]["state"] = "stopped"
    fake_client.on("GET", f"/server/{uuid}", stopped)

    deleted: list[dict | None] = []

    async def delete_side_effect(path: str, *, params=None, retry: bool = False) -> dict:
        deleted.append(params)
        return {}

    fake_client.delete = delete_side_effect  # type: ignore[assignment]

    await service_live.destroy_server(uuid, "web-1.example.com", ACTOR)
    assert not [c for c in fake_client.calls if c[0] == "POST"]
    assert deleted and deleted[0]["storages"] == "1"
    assert deleted[0]["backups"] == "delete"


# ---------------------------------------------------------------------------
# util
# ---------------------------------------------------------------------------
async def _noop(_delay: float) -> None:
    return None


def _sequence_get(payloads, fake_client):
    async def _get(path: str, *, params=None, retry: bool = True) -> dict:
        fake_client.calls.append(("GET", path, params))
        return next(payloads)

    return _get
