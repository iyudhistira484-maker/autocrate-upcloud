"""Test normalisasi model terhadap bentuk respons UpCloud."""

from __future__ import annotations

from datetime import timezone

from app.upcloud.models import (
    AccountInfo,
    Plan,
    PriceBook,
    ServerDetail,
    ServerSummary,
    StorageSummary,
    Template,
    Zone,
)
from tests.conftest import load_fixture


def test_account_memakai_total_credits_jika_ada() -> None:
    info = AccountInfo.from_api(load_fixture("account.json"))
    assert info.username == "contoh-user"
    assert info.total_credits == 42.5
    assert info.resource_limits["cores"] == 64
    assert info.trial_mode is False


def test_account_fallback_ke_credits() -> None:
    info = AccountInfo.from_api({"account": {"username": "u", "credits": 9.5}})
    assert info.total_credits == 9.5
    assert info.paid_credits is None


def test_zone_public_flag() -> None:
    zones = [Zone.from_api(z) for z in load_fixture("zones.json")["zones"]["zone"]]
    assert [z.id for z in zones if z.public] == ["fi-hel1", "de-fra1", "sg-sin1"]


def test_plan_normalisasi_tipe() -> None:
    plans = [Plan.from_api(p) for p in load_fixture("plans.json")["plans"]["plan"]]
    first = plans[0]
    assert first.core_number == 1
    assert first.memory_mb == 1024
    assert first.memory_gb == 1.0
    assert first.current_offering is True
    assert plans[3].current_offering is False
    assert plans[2].storage_size_gb == 0


def test_template_windows_dan_lisensi() -> None:
    templates = [Template.from_api(t) for t in load_fixture("templates.json")["storages"]["storage"]]
    debian, _, windows, private = templates
    assert debian.template_type == "cloud-init"
    assert debian.requires_license is False
    assert windows.is_windows is True
    assert windows.requires_license is True
    assert private.zone is None


def test_price_book_membaca_item_dan_menandai_degraded() -> None:
    book = PriceBook.from_api(load_fixture("prices.json"))
    assert book.currency == "USD"
    assert book.degraded is False
    assert book.zone("fi-hel1").get("server_core").price == 2.4
    assert book.zone("sg-sin1") is None

    tanpa_nama = PriceBook.from_api({"prices": {"currency": "USD", "zone": [{"server_core": {"amount": 1, "price": 1}}]}})
    assert tanpa_nama.degraded is True
    assert tanpa_nama.zones == {}


def test_server_summary_created_epoch_dan_state_aktif() -> None:
    summaries = [ServerSummary.from_api(s) for s in load_fixture("servers.json")["servers"]["server"]]
    assert summaries[0].created_at.tzinfo is not None
    assert summaries[0].created_at.tzinfo == timezone.utc
    assert summaries[0].created_at.year == 2025
    assert summaries[0].core_number == 1
    assert summaries[1].tags == ("db",)
    assert all(s.is_active for s in summaries)

    pending = ServerSummary.from_api({"uuid": "x", "state": "pending_delete"})
    assert pending.is_active is False


def test_server_detail_ip_prioritas_dan_disk_terbesar() -> None:
    detail = ServerDetail.from_api(load_fixture("server_detail.json"))
    assert detail.public_ipv4 == "203.0.113.20"
    assert detail.public_ipv6 is None
    assert detail.primary_ip == "203.0.113.20"
    assert detail.primary_disk_gb == 25
    assert detail.firewall is False
    assert detail.metadata_enabled is True


def test_server_detail_ipv6_saja() -> None:
    detail = ServerDetail.from_api(
        {
            "server": {
                "uuid": "x",
                "ip_addresses": {
                    "ip_address": [
                        {"address": "2001:db8::1", "access": "public", "family": "IPv6"},
                    ]
                },
            }
        }
    )
    assert detail.public_ipv4 is None
    assert detail.primary_ip == "2001:db8::1"


def test_server_detail_password_tidak_ikut_di_summary() -> None:
    detail = ServerDetail.from_api(load_fixture("server_create_response.json"))
    assert detail.one_time_password == "ContohPasswordSekaliPakai123"
    assert not hasattr(detail.to_summary(), "one_time_password")


def test_storage_summary_parsing_iso_datetime() -> None:
    storages = [StorageSummary.from_api(s) for s in load_fixture("storages.json")["storages"]["storage"]]
    assert storages[0].created_at is not None
    assert storages[0].created_at.year == 2025
    assert storages[0].size_gb == 25
    assert storages[0].tier == "maxiops"


def test_nilai_kosong_tidak_melempar() -> None:
    detail = ServerDetail.from_api({"server": {}})
    assert detail.uuid == ""
    assert detail.ip_addresses == ()
    assert detail.created_at is None
