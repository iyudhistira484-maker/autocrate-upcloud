"""Test /list, detail, aksi daya, dan hapus dengan konfirmasi hostname."""

from __future__ import annotations


from app.upcloud.models import ServerDetail
from tests.conftest import load_fixture

UUID = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"


async def seed_server(harness, *, hostname: str = "web-1.example.com", state: str = "started") -> ServerDetail:
    """Buat server dry-run langsung di state service agar test ringkas."""
    server = await harness.service.dry_state.create_server(
        title=hostname.split(".")[0],
        hostname=hostname,
        zone="fi-hel1",
        plan="1xCPU-1GB",
        storage_size_gb=25,
        create_password=False,
    )
    if state != "started":
        server = await harness.service.dry_state.set_state(server.uuid, state)
    return server


# ---------------------------------------------------------------------------
# Daftar & detail
# ---------------------------------------------------------------------------
async def test_list_kosong(harness) -> None:
    await harness.send("/list")
    assert "Belum ada VPS" in harness.last_text()


async def test_list_menampilkan_server_dan_tombol(harness) -> None:
    await seed_server(harness)
    await harness.send("/list")
    text = harness.last_text()
    assert "web-1" in text
    assert "Berjalan" in text
    assert "Terpakai: <code>1/5</code>" in text
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert any("web-1" in label for label in labels)
    assert "Kembali" in labels


async def test_detail_server(harness) -> None:
    server = await seed_server(harness)
    await harness.send("/list")
    await harness.click(f"act:server:{server.uuid}")

    text = harness.last_text()
    assert "web-1" in text
    assert server.uuid in text
    assert "203.0.113." in text
    assert "<code>25 GB</code>" in text
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Stop" in labels
    assert "Restart" in labels
    assert "Hapus" in labels
    assert "Start" not in labels


async def test_detail_server_stopped_menampilkan_start(harness) -> None:
    server = await seed_server(harness, state="stopped")
    await harness.send("/list")
    await harness.click(f"act:server:{server.uuid}")
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Start" in labels
    assert "Stop" not in labels


# ---------------------------------------------------------------------------
# Aksi daya
# ---------------------------------------------------------------------------
async def test_stop_start_restart_lewat_tombol(harness) -> None:
    server = await seed_server(harness)
    await harness.send("/list")

    harness.reset_output()
    await harness.click(f"act:stop:{server.uuid}")
    assert "VPS dihentikan" in harness.last_text()
    assert "Berhenti" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid).state == "stopped"

    harness.reset_output()
    await harness.click(f"act:start:{server.uuid}")
    assert "VPS dinyalakan" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid).state == "started"

    harness.reset_output()
    await harness.click(f"act:restart:{server.uuid}")
    assert "di-restart" in harness.last_text()

    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, _ = repo.list_logs(session)
    actions = {row.action for row in rows}
    assert {"stop_server", "start_server", "restart_server"} <= actions


async def test_aksi_pada_state_tidak_sesuai_ditolak(harness) -> None:
    server = await seed_server(harness, state="stopped")
    await harness.send("/list")
    harness.reset_output()
    await harness.click(f"act:stop:{server.uuid}")
    assert "Tidak berhasil" in harness.last_text()
    assert "stopped" in harness.last_text()

    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, _ = repo.list_logs(session)
    assert rows and rows[0].status == "failed"


# ---------------------------------------------------------------------------
# Hapus
# ---------------------------------------------------------------------------
async def test_hapus_meminta_ketik_hostname(harness) -> None:
    server = await seed_server(harness)
    await harness.send("/list")
    await harness.click(f"act:delete:{server.uuid}")
    assert "Hapus VPS" in harness.last_text()
    assert "Ketik hostname persis" in harness.last_text()

    harness.reset_output()
    await harness.click(f"act:deleteconfirm:{server.uuid}")
    assert "Ketik hostname persis" in harness.last_text()


async def test_hapus_konfirmasi_salah_tidak_menghapus(harness) -> None:
    server = await seed_server(harness)
    await harness.send("/list")
    await harness.click(f"act:delete:{server.uuid}")
    await harness.click(f"act:deleteconfirm:{server.uuid}")

    await harness.send("web-2.example.com")
    assert "Konfirmasi tidak cocok" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid) is not None

    # Huruf besar juga tidak cocok (case-sensitive)
    await harness.send("WEB-1.EXAMPLE.COM")
    assert "Konfirmasi tidak cocok" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid) is not None


async def test_hapus_konfirmasi_benar(harness) -> None:
    server = await seed_server(harness)
    await harness.send("/list")
    await harness.click(f"act:delete:{server.uuid}")
    await harness.click(f"act:deleteconfirm:{server.uuid}")
    harness.reset_output()
    await harness.send("web-1.example.com")

    assert "VPS dihapus" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid) is None

    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, _ = repo.list_logs(session)
        created = repo.list_created_servers(session)
    assert rows[0].action == "delete_server"
    assert rows[0].status == "ok"
    # registry tidak lagi menampilkan server aktif
    assert all(row.destroyed_at is not None for row in created)


async def test_hapus_server_berjalan_melalui_urutan_stop(harness) -> None:
    server = await seed_server(harness, state="started")
    await harness.send("/list")
    await harness.click(f"act:delete:{server.uuid}")
    await harness.click(f"act:deleteconfirm:{server.uuid}")
    await harness.send("web-1.example.com")
    assert "VPS dihapus" in harness.last_text()
    assert harness.service.dry_state.get_server(server.uuid) is None


async def test_daftar_paginasi_lebih_dari_satu_halaman(harness) -> None:
    for index in range(8):
        await harness.service.dry_state.create_server(
            title=f"srv-{index}",
            hostname=f"srv-{index}.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=False,
        )
    await harness.send("/list")
    text = harness.last_text()
    assert "Halaman <code>1/2</code>" in text
    assert "8 VPS" in text
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Berikutnya" in labels

    await harness.click("act:listpage:1")
    assert "Halaman <code>2/2</code>" in harness.last_text()
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Sebelumnya" in labels


async def test_daftar_error_api_dijelaskan(harness) -> None:
    from app.core.errors import UpCloudAuthError

    harness.service.client.fail("GET", "/server", UpCloudAuthError())
    await harness.send("/list")
    text = harness.last_text()
    assert "Tidak berhasil" in text
    assert "Token API UpCloud tidak valid" in text
    assert "UPCLOUD_API_TOKEN" in text


async def test_balance_saldo_di_bawah_minimum(harness) -> None:
    payload = load_fixture("account.json")
    payload["account"]["credits"] = 0
    payload["account"]["credits_breakdown"]["total_credits"] = 0
    harness.service.client.on("GET", "/account", payload)
    harness.service.cache.invalidate()
    assert harness.service.settings.min_credits_required > 0
    await harness.send("/balance")
    text = harness.last_text()
    # Nominal tidak bocor; cukup status di bawah ambang.
    assert "USD 0,00" not in text, harness.all_text()
    assert "di bawah ambang minimum" in text
    assert "Tambah kredit" in text


# ---------------------------------------------------------------------------
# VPS yang sudah hilang (tombol dari pesan lama)
# ---------------------------------------------------------------------------
HILANG = "00000000-0000-4000-8000-0000000000ff"


def _siapkan_hilang(harness) -> None:
    from app.core.errors import UpCloudNotFoundError

    err = UpCloudNotFoundError(status_code=404, error_code="SERVER_NOT_FOUND")
    harness.service.client.fail("GET", f"/server/{HILANG}", err)
    harness.service.client.fail("POST", f"/server/{HILANG}/start", err)
    harness.service.client.fail("POST", f"/server/{HILANG}/stop", err)
    harness.service.client.fail("DELETE", f"/server/{HILANG}", err)


async def test_aksi_pada_vps_yang_sudah_hilang_memberi_jalan_keluar(harness) -> None:
    """Dulu hanya "Tidak berhasil / Sumber daya tidak ditemukan" tanpa solusi."""
    await seed_server(harness)
    _siapkan_hilang(harness)

    await harness.click(f"act:start:{HILANG}")

    teks = harness.last_text()
    assert "sudah tidak ada" in teks
    assert "Daftar VPS" in teks, "tidak ada daftar pengganti"
    assert "Sumber daya tidak ditemukan" not in teks
    # Tombol pada daftar baru harus bisa dipakai lagi.
    tombol = [cb for row in harness.last_markup_rows() for _label, cb in row]
    assert any(cb.startswith("act:server:") for cb in tombol)


async def test_hapus_vps_yang_sudah_hilang_tidak_menampilkan_galat_mentah(harness) -> None:
    await seed_server(harness)
    _siapkan_hilang(harness)

    await harness.click(f"act:delete:{HILANG}")

    teks = harness.last_text()
    assert "sudah tidak ada" in teks
    assert "Daftar VPS" in teks
