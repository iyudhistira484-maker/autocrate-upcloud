"""Test service: data referensi, estimasi biaya, dan resolusi/validasi spec."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from tests.conftest import load_fixture

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"


def siapkan_referensi(fake_client) -> None:
    fake_client.on("GET", "/account", load_fixture("account.json"))
    fake_client.on("GET", "/zone", load_fixture("zones.json"))
    fake_client.on("GET", "/plan", load_fixture("plans.json"))
    fake_client.on("GET", "/storage/template", load_fixture("templates.json"))
    fake_client.on("GET", "/price", load_fixture("prices.json"))


# ---------------------------------------------------------------------------
# Data referensi & cache
# ---------------------------------------------------------------------------
async def test_data_referensi_di_cache_satu_jam(service, fake_client) -> None:
    siapkan_referensi(fake_client)

    await service.list_zones()
    await service.list_zones()
    await service.list_plans()
    await service.list_plans()

    zone_calls = [c for c in fake_client.calls if c[1] == "/zone"]
    plan_calls = [c for c in fake_client.calls if c[1] == "/plan"]
    assert len(zone_calls) == 1
    assert len(plan_calls) == 1


async def test_refresh_memuat_ulang(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    await service.list_zones()
    await service.list_zones(refresh=True)
    assert len([c for c in fake_client.calls if c[1] == "/zone"]) == 2


async def test_template_privat_difilter(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    templates = await service.list_templates()
    assert len(templates) == 3
    assert all("internal" not in t.title.lower() for t in templates)


async def test_prefill_defaults_dari_api(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    defaults = await service.prefill_defaults()
    assert defaults["zone"] == "fi-hel1"
    assert defaults["plan"] == "1xCPU-1GB"
    assert defaults["template_uuid"] == "01000000-0000-4000-9000-000000000001"
    # Template hanya 4 GB, tapi UpCloud menolak storage < 10 GB, jadi prefill di-clamp.
    assert defaults["storage_size_gb"] == "10"


# ---------------------------------------------------------------------------
# Estimasi biaya
# ---------------------------------------------------------------------------
async def test_estimasi_biaya_dari_harga_api(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    spec = await service.resolve_spec(
        hostname="app-1.example.com",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=25,
        ssh_public_keys=ED25519,
    )
    estimate = await service.estimate_cost(spec)

    # 1 core × 2.4 + (1024/256) × 0.9 + 25 × 0.06 = 2.4 + 3.6 + 1.5 = 7.5
    assert estimate.available is True
    assert estimate.currency == "USD"
    assert estimate.monthly_total == pytest.approx(7.5)
    labels = [line.label for line in estimate.lines]
    assert any("CPU" in label for label in labels)
    assert any("Memori" in label for label in labels)
    assert any("Storage" in label for label in labels)


async def test_estimasi_menambahkan_lisensi_windows(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    spec = await service.resolve_spec(
        hostname="win-1.example.com",
        zone="fi-hel1",
        plan="2xCPU-4GB",
        template_uuid="01000000-0000-4000-9000-000000000003",
        storage_size_gb=30,
        ssh_public_keys=ED25519,
    )
    estimate = await service.estimate_cost(spec)
    license_lines = [line for line in estimate.lines if "Lisensi" in line.label]
    assert len(license_lines) == 1
    # 0.09 per jam × 730 jam = 65.7
    assert license_lines[0].amount_monthly == pytest.approx(65.7)
    assert estimate.monthly_total is not None and estimate.monthly_total > 65.7


async def test_estimasi_tidak_menebak_bila_harga_zone_tidak_ada(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    spec = await service.resolve_spec(
        hostname="sg-1.example.com",
        zone="sg-sin1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=25,
        ssh_public_keys=ED25519,
    )
    estimate = await service.estimate_cost(spec)
    assert estimate.available is False
    assert estimate.monthly_total is None
    assert "sg-sin1" in (estimate.unavailable_reason or "")


async def test_estimasi_menandai_komponen_harga_hilang(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    spec = await service.resolve_spec(
        hostname="fra-1.example.com",
        zone="de-fra1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=25,
        ssh_public_keys=ED25519,
    )
    estimate = await service.estimate_cost(spec)
    assert estimate.available is False
    assert "storage_maxiops" in (estimate.unavailable_reason or "")


async def test_estimasi_tidak_nol_untuk_data_hilang(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    fake_client.on("GET", "/price", {"prices": {"currency": "USD", "zone": [{"server_core": {"amount": 1, "price": 1}}]}})
    spec = await service.resolve_spec(
        hostname="x-1.example.com",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=25,
        ssh_public_keys=ED25519,
    )
    estimate = await service.estimate_cost(spec)
    assert estimate.monthly_total is None
    assert estimate.unavailable_reason


# ---------------------------------------------------------------------------
# Resolusi spec
# ---------------------------------------------------------------------------
async def test_resolve_spec_valid(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    spec = await service.resolve_spec(
        hostname="  App-1.Example.COM ",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb="25",
        ssh_public_keys=ED25519,
    )
    assert spec.hostname == "app-1.example.com"
    assert spec.title == "app-1"
    assert spec.storage_size_gb == 25
    assert spec.ssh_public_keys == (ED25519,)
    assert spec.create_password is False


async def test_resolve_spec_menolak_zone_privat(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="fi-hel2",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
    assert "publik" in excinfo.value.message


async def test_resolve_spec_menolak_zone_asing(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="xx-nowhere1",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
    assert excinfo.value.field == "zone"


async def test_resolve_spec_menolak_plan_legacy(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="fi-hel1",
            plan="LEGACY-1xCPU-2GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
    assert "penawaran aktif" in excinfo.value.message


async def test_resolve_spec_menolak_storage_di_bawah_batas(service, fake_client) -> None:
    """Batas bawah = max(ukuran template, 10 GB) sesuai aturan storage."""
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=9,
            ssh_public_keys=ED25519,
        )
    assert excinfo.value.field == "storage_size_gb"

    # 10 GB valid untuk template 4 GB.
    spec = await service.resolve_spec(
        hostname="a.example.com",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=10,
        ssh_public_keys=ED25519,
    )
    assert spec.storage_size_gb == 10


async def test_resolve_spec_wajib_ssh_atau_password(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=25,
            ssh_public_keys=[],
        )
    assert excinfo.value.field == "ssh_public_keys"

    spec = await service.resolve_spec(
        hostname="a.example.com",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        template_uuid="01000000-0000-4000-9000-000000000001",
        storage_size_gb=25,
        create_password=True,
    )
    assert spec.create_password is True
    assert spec.ssh_public_keys == ()


async def test_resolve_spec_menolak_template_asing(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError) as excinfo:
        await service.resolve_spec(
            hostname="a.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-0000000000ff",
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
    assert excinfo.value.field == "template_uuid"


async def test_resolve_spec_menolak_hostname_tidak_valid(service, fake_client) -> None:
    siapkan_referensi(fake_client)
    with pytest.raises(ValidationError):
        await service.resolve_spec(
            hostname="app_1.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            template_uuid="01000000-0000-4000-9000-000000000001",
            storage_size_gb=25,
            ssh_public_keys=ED25519,
        )
