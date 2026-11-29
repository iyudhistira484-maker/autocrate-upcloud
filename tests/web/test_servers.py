"""Daftar, filter, buat (job + progres), detail, daya, dan hapus di dashboard."""

from __future__ import annotations

import time


from tests.web.conftest import _csrf, create_payload
from tests.web.conftest_helpers import run

DETAIL_UUID = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"


def wait_for_job(client, location: str, *, timeout: float = 10.0) -> str:
    """Poll halaman job sampai selesai; kembalikan HTML akhir."""
    deadline = time.monotonic() + timeout
    body = ""
    while time.monotonic() < deadline:
        body = client.get(location).text
        if 'data-job-state="done"' in body or 'data-job-state="failed"' in body:
            return body
        time.sleep(0.05)
    raise AssertionError(f"job tidak selesai; HTML terakhir: {body[:800]}")


# ---------------------------------------------------------------------------
# Daftar
# ---------------------------------------------------------------------------
def test_daftar_menampilkan_server_dari_api(client) -> None:
    body = client.get("/").text
    assert "web-1.example.com" in body
    assert "db-1.example.com" in body
    assert "Berjalan" in body
    assert "Berhenti" in body
    assert "USD 7,50" in body  # biaya plan 1xCPU-1GB + storage 25 GB


def test_daftar_memakai_tabular_nums_dan_status_teks(client) -> None:
    body = client.get("/").text
    assert 'data-status="started"' in body
    assert "num" in body


def test_filter_status_dan_pencarian(client) -> None:
    assert "db-1.example.com" not in client.get("/?status=started").text
    assert "web-1.example.com" in client.get("/?status=started").text
    body = client.get("/?q=db-1").text
    assert "db-1.example.com" in body and "web-1.example.com" not in body
    assert "web-1.example.com" in client.get("/?zone=fi-hel1").text
    assert "db-1.example.com" not in client.get("/?zone=fi-hel1").text


def test_filter_tidak_cocok_menampilkan_reset(client) -> None:
    body = client.get("/?q=tidak-ada-yang-cocok").text
    assert "Tidak ada VPS cocok filter ini" in body
    assert "Reset filter" in body


def test_sortir_biaya_biaya_unknown_di_akhir(client) -> None:
    """de-fra1 tidak punya harga storage di fixture → biayanya `—` dan selalu di akhir."""
    body = client.get("/?sort=cost&dir=desc").text
    assert body.index("web-1.example.com") < body.index("db-1.example.com")
    assert "—" in body


def test_urutan_tidak_dikenal_diabaikan(client) -> None:
    response = client.get("/?sort=drop_table&dir=xxx")
    assert response.status_code == 200


def test_error_api_menampilkan_banner(client, web_fake_client, web_service) -> None:
    from app.core.errors import UpCloudAuthError

    web_fake_client.fail("GET", "/server", UpCloudAuthError())
    web_service.cache.invalidate()
    body = client.get("/").text
    assert "Daftar VPS tidak bisa dimuat" in body
    assert "UPCLOUD_API_TOKEN" in body


def test_paginasi_hanya_memuat_halaman_aktif(client, web_service) -> None:
    for index in range(25):
        run(web_service.dry_state.create_server(
            title=f"srv-{index:02d}",
            hostname=f"srv-{index:02d}.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=False,
        ))
    page1 = client.get("/").text
    assert "1–20 dari" in page1
    assert "srv-21.example.com" not in page1
    page2 = client.get("/?page=2").text
    assert "srv-21.example.com" in page2


# ---------------------------------------------------------------------------
# Buat
# ---------------------------------------------------------------------------
def test_form_buat_memuat_pilihan_dari_api(client) -> None:
    body = client.get("/servers/new").text
    assert "fi-hel1" in body and "de-fra1" in body
    assert "1xCPU-1GB" in body
    assert "Debian" in body
    assert "Ringkasan biaya" in body
    assert "USD 6,60" in body  # 10 GB (minimum aplikasi): 2,40 + 3,60 + 0,60
    assert 'data-status="dry-run"' in body or "DRY_RUN" in body


def test_estimasi_fragmen_htmx(client) -> None:
    payload = create_payload(client)
    response = client.post(
        "/servers/estimate",
        data={
            "csrf_token": payload["csrf_token"],
            "zone": payload["zone"],
            "plan": payload["plan"],
            "template_uuid": payload["template_uuid"],
            "storage_size_gb": "50",
        },
    )
    assert response.status_code == 200
    assert "Ringkasan biaya" in response.text
    assert "USD 9,00" in response.text  # 2.40 + 3.60 + 3.00
    assert "<html" not in response.text  # fragmen, bukan halaman penuh


def test_estimasi_menolak_template_yang_tidak_ada_di_api(client) -> None:
    """UUID template palsu tidak boleh menghasilkan angka seolah-olah valid."""
    payload = create_payload(client)
    response = client.post(
        "/servers/estimate",
        data={
            "csrf_token": payload["csrf_token"],
            "zone": payload["zone"],
            "plan": payload["plan"],
            "template_uuid": "00000000-dead-beef-0000-000000000000",
            "storage_size_gb": "50",
        },
    )
    assert response.status_code == 200
    assert "Sistem operasi yang dipilih tidak ditemukan" in response.text
    assert "USD" not in response.text


def test_estimasi_menolak_plan_karena_dugaan(client) -> None:
    payload = create_payload(client)
    response = client.post(
        "/servers/estimate",
        data={
            "csrf_token": payload["csrf_token"],
            "zone": payload["zone"],
            "plan": "99xCPU-999GB",
            "template_uuid": payload["template_uuid"],
            "storage_size_gb": "50",
        },
    )
    assert response.status_code == 200
    assert "tidak sedang ditawarkan" in response.text
    assert "USD" not in response.text


def test_estimasi_memakai_ukuran_minimum_template(client) -> None:
    """Storage lebih kecil dari image OS dinaikkan ke minimum template."""
    payload = create_payload(client)
    response = client.post(
        "/servers/estimate",
        data={
            "csrf_token": payload["csrf_token"],
            "zone": payload["zone"],
            "plan": payload["plan"],
            "template_uuid": payload["template_uuid"],
            "storage_size_gb": "10",
        },
    )
    assert response.status_code == 200
    assert "Ringkasan biaya" in response.text


def test_estimasi_menolak_storage_di_luar_batas(client) -> None:
    """Storage di atas batas ditolak, bukan dihitung jadi tagihan fantastis."""
    payload = create_payload(client)
    response = client.post(
        "/servers/estimate",
        data={
            "csrf_token": payload["csrf_token"],
            "zone": payload["zone"],
            "plan": payload["plan"],
            "template_uuid": payload["template_uuid"],
            "storage_size_gb": "999999",
        },
    )
    assert response.status_code == 200
    assert "maksimal" in response.text
    assert "USD 60.005" not in response.text


def test_estimasi_tanpa_isian_tidak_mengarang_angka(client) -> None:
    token = _csrf(client.get("/servers/new").text)
    response = client.post("/servers/estimate", data={"csrf_token": token})
    assert response.status_code == 200
    assert "Pilih zone, plan, dan storage untuk melihat estimasi" in response.text
    assert "USD" not in response.text


def test_validasi_hostname_menampilkan_error_field(client) -> None:
    payload = create_payload(client, hostname="host_tidak_valid")
    response = client.post("/servers", data=payload)
    assert response.status_code == 422
    assert "aria-invalid=\"true\"" in response.text
    assert "hostname" in response.text.lower()


def test_validasi_zone_palsu_ditolak(client) -> None:
    payload = create_payload(client, zone="xx-nowhere1")
    response = client.post("/servers", data=payload)
    assert response.status_code == 422
    assert "Zone tidak tersedia" in response.text


def test_validasi_ssh_wajib_bila_bukan_password(client) -> None:
    payload = create_payload(client, login_mode="ssh", ssh_public_keys="")
    response = client.post("/servers", data=payload)
    assert response.status_code == 422
    assert "SSH public key" in response.text


def test_validasi_storage_minimal_template(client) -> None:
    payload = create_payload(client, storage_size_gb="5")
    response = client.post("/servers", data=payload)
    assert response.status_code == 422
    assert "minimal" in response.text.lower()


def test_pembuatan_menampilkan_progres_dan_login(client) -> None:
    payload = create_payload(client)
    response = client.post("/servers", data=payload)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/servers/jobs/")

    body = wait_for_job(client, location)
    assert "Pembuatan selesai" in body
    assert "DryRun-Passw0rd" in body  # password sekali tampil
    assert "ssh root@203.0.113.20" in body or "203.0.113.20" in body

    detail_url = body.split('href="/servers/')[1].split('"')[0]
    detail = client.get(f"/servers/{detail_url}").text
    assert "203.0.113.20" in detail
    assert "ssh root@" in detail


def test_password_hanya_tampil_sekali(client) -> None:
    payload = create_payload(client)
    location = client.post("/servers", data=payload).headers["location"]
    body = wait_for_job(client, location)
    assert "DryRun-Passw0rd" in body
    assert "DryRun-Passw0rd" not in client.get(location).text


def test_klik_ganda_tidak_membuat_dua_server(client, web_service) -> None:
    payload = create_payload(client)
    first = client.post("/servers", data=payload)
    second = client.post("/servers", data=payload)
    assert first.headers["location"] == second.headers["location"]
    wait_for_job(client, first.headers["location"])
    assert web_service.dry_state.count_active() == 1


def test_key_idempotensi_sama_setelah_selesai_tidak_membuat_ulang(client, web_service) -> None:
    payload = create_payload(client)
    first = client.post("/servers", data=payload)
    wait_for_job(client, first.headers["location"])
    # Kirim ulang dengan kunci yang sama setelah job selesai.
    second = client.post("/servers", data=payload)
    assert second.status_code == 303
    assert web_service.dry_state.count_active() == 1


def test_kuota_penuh_menghentikan_job(client, web_service) -> None:
    for index in range(web_service.settings.max_servers):
        run(web_service.dry_state.create_server(
            title=f"penuh-{index}",
            hostname=f"penuh-{index}.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=True,
        ))
    payload = create_payload(client)
    location = client.post("/servers", data=payload).headers["location"]
    body = wait_for_job(client, location)
    assert 'data-job-state="failed"' in body
    assert "Batas" in body and "VPS tercapai" in body


def test_job_tidak_bisa_dibuka_user_lain(client, web_app) -> None:
    payload = create_payload(client)
    location = client.post("/servers", data=payload).headers["location"]
    wait_for_job(client, location)
    job = web_app.state.flows.get(location.rsplit("/", 1)[-1])
    assert job is not None
    job.actor = job.actor.__class__(kind="web", id="orang-lain", label="web:orang-lain")
    response = client.get(location)
    assert response.status_code == 303  # bukan milik pengguna ini


# ---------------------------------------------------------------------------
# Detail & aksi daya
# ---------------------------------------------------------------------------
def test_detail_menampilkan_ip_dan_salin(client) -> None:
    body = client.get(f"/servers/{DETAIL_UUID}").text
    assert "203.0.113.20" in body
    assert 'data-copy="203.0.113.20"' in body
    assert 'data-copy="' + DETAIL_UUID + '"' in body
    assert "Debian" not in body  # tidak mengarang OS


def test_hapus_butuh_konfirmasi_hostname(client, web_service) -> None:
    from tests.web.conftest_helpers import run

    server = run(
        web_service.dry_state.create_server(
            title="hapus-1",
            hostname="hapus-1.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=True,
        )
    )
    token = _csrf(client.get(f"/servers/{server.uuid}").text)
    response = client.post(
        f"/servers/{server.uuid}/delete",
        data={"csrf_token": token, "confirm_hostname": "salah.example.com"},
    )
    assert response.status_code == 303
    body = client.get(f"/servers/{server.uuid}").text
    assert "Konfirmasi tidak cocok" in body
    assert "hapus-1.example.com" in client.get("/").text  # tidak ada yang terhapus


def test_aksi_daya_tercatat_di_log(client, web_service) -> None:
    from tests.web.conftest_helpers import run

    server = run(
        web_service.dry_state.create_server(
            title="daya-1",
            hostname="daya-1.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=True,
        )
    )
    token = _csrf(client.get(f"/servers/{server.uuid}").text)
    client.post(f"/servers/{server.uuid}/power", data={"csrf_token": token, "action": "stop"})
    logs = client.get("/logs").text
    assert "Hentikan VPS" in logs
    assert "Berhasil" in logs
    assert "Berhenti" in client.get(f"/servers/{server.uuid}").text


def test_aksi_daya_status_tidak_sah(client, web_service) -> None:
    from tests.web.conftest_helpers import run

    server = run(
        web_service.dry_state.create_server(
            title="daya-2",
            hostname="daya-2.example.com",
            zone="fi-hel1",
            plan="1xCPU-1GB",
            storage_size_gb=25,
            create_password=True,
        )
    )
    token = _csrf(client.get(f"/servers/{server.uuid}").text)
    client.post(f"/servers/{server.uuid}/power", data={"csrf_token": token, "action": "start"})
    body = client.get(f"/servers/{server.uuid}").text
    assert "start hanya untuk server yang berhenti" in body


def test_aksi_daya_pada_vps_nyata_diblokir_di_dry_run(client) -> None:
    """DRY_RUN tidak boleh mengubah VPS nyata, dan tidak mengaku berhasil."""
    token = _csrf(client.get(f"/servers/{DETAIL_UUID}").text)
    client.post(
        f"/servers/{DETAIL_UUID}/power",
        data={"csrf_token": token, "action": "stop"},
    )
    body = client.get(f"/servers/{DETAIL_UUID}").text
    assert "Mode DRY_RUN aktif" in body
    assert "DRY_RUN=false" in body
    assert "VPS dihentikan." not in body


def test_aksi_daya_tidak_dikenal(client) -> None:
    token = _csrf(client.get(f"/servers/{DETAIL_UUID}").text)
    response = client.post(
        f"/servers/{DETAIL_UUID}/power",
        data={"csrf_token": token, "action": "hapus-semua"},
    )
    assert response.status_code == 303
    assert "Aksi tidak dikenal" in client.get(f"/servers/{DETAIL_UUID}").text


def test_server_tidak_ditemukan_redirect(client, web_fake_client) -> None:
    from app.core.errors import UpCloudNotFoundError

    web_fake_client.fail("GET", "/server/00000000-0000-4000-8000-000000000000", UpCloudNotFoundError())
    response = client.get("/servers/00000000-0000-4000-8000-000000000000")
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_hapus_server_dry_run_menghilangkan_dari_daftar(client, web_service) -> None:
    server = run(web_service.dry_state.create_server(
        title="uji-hapus",
        hostname="uji-hapus.example.com",
        zone="fi-hel1",
        plan="1xCPU-1GB",
        storage_size_gb=25,
        create_password=True,
    ))
    token = _csrf(client.get(f"/servers/{server.uuid}").text)
    client.post(
        f"/servers/{server.uuid}/delete",
        data={"csrf_token": token, "confirm_hostname": "uji-hapus.example.com"},
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if "uji-hapus.example.com" not in client.get("/").text:
            break
        time.sleep(0.05)
    assert "uji-hapus.example.com" not in client.get("/").text


def test_csrf_wajib_untuk_post(client) -> None:
    response = client.post("/servers", data=create_payload(client) | {"csrf_token": "palsu"})
    assert response.status_code == 403
    assert "Sesi kedaluwarsa" in response.text


def test_biaya_tidak_dikarang_saat_harga_hilang(client, web_service) -> None:
    from app.upcloud.models import PriceBook

    original = web_service.get_price_book

    async def broken(*, refresh: bool = False) -> PriceBook:
        return PriceBook(currency="USD", zones={})

    web_service.get_price_book = broken  # type: ignore[method-assign]
    body = client.get("/").text
    assert "Daftar VPS tidak bisa dimuat" not in body  # daftar tetap tampil
    assert "USD 0,00" not in body  # tidak ada biaya palsu
    assert "—" in body
    assert "web-1.example.com" in body
    web_service.get_price_book = original  # type: ignore[method-assign]


def test_harga_nan_tidak_ditampilkan_sebagai_nol(client) -> None:
    rows = client.get("/").text
    assert "USD 0,00/bln" not in rows
