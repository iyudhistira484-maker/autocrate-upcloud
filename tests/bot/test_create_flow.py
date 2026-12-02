"""Test wizard /create end-to-end lewat Dispatcher.

Menguji: urutan langkah, tombol Kembali/Batal, validasi input, ringkasan biaya,
konfirmasi, perlindungan klik dua kali, dan password sekali pakai.
"""

from __future__ import annotations


from aiogram.fsm.storage.base import StorageKey

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"


def key() -> StorageKey:
    return StorageKey(bot_id=42, chat_id=111, user_id=111)


async def state_of(harness) -> str | None:
    return await harness.storage.get_state(key())


async def data_of(harness) -> dict:
    return await harness.storage.get_data(key())


async def walk_to_summary(harness, *, ssh: bool = True) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    await harness.click("act:os:01000000-0000-4000-9000-000000000001")
    await harness.click("act:storage:next")
    await harness.send("app-1.example.com")
    if ssh:
        await harness.send(ED25519)
    else:
        await harness.click("act:ssh:password")


# ---------------------------------------------------------------------------
# Langkah-langkah
# ---------------------------------------------------------------------------
async def test_wizard_langkah_awal(harness) -> None:
    await harness.send("/create")
    assert "Pilih zone" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:zone"

    await harness.click("act:zone:fi-hel1")
    assert "Pilih plan" in harness.last_text()
    assert "fi-hel1" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:plan"

    await harness.click("act:plan:1xCPU-1GB")
    assert "Pilih sistem operasi" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:os"

    await harness.click("act:os:01000000-0000-4000-9000-000000000001")
    assert "Ukuran storage" in harness.last_text()
    assert "Minimum: <code>10 GB</code>" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:storage"


async def test_zone_privat_tidak_ditawarkan(harness) -> None:
    await harness.send("/create")
    assert "fi-hel2" not in harness.all_text()


async def test_wizard_sampai_ringkasan_dengan_ssh(harness) -> None:
    await walk_to_summary(harness)
    text = harness.last_text()
    assert "Ringkasan pembuatan VPS" in text
    assert "app-1.example.com" in text
    # 1 core 2.40 + 1 GiB 3.60 + 10 GB maxiops 0.60 = 6.60
    assert "USD 6,60" in text
    assert "1 SSH key" in text
    assert await state_of(harness) == "CreateFlow:confirm"

    data = await data_of(harness)
    assert data["zone"] == "fi-hel1"
    assert data["plan"] == "1xCPU-1GB"
    assert data["storage_size_gb"] == 10
    assert data["idempotency_key"]
    assert "password" not in data


async def test_summary_tombol_konfirmasi_dan_navigasi(harness) -> None:
    await walk_to_summary(harness)
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Konfirmasi dan buat" in labels
    assert "Kembali" in labels
    assert "Batal" in labels
    assert all(len(row) <= 2 for row in harness.last_markup_rows())


# ---------------------------------------------------------------------------
# Validasi & navigasi
# ---------------------------------------------------------------------------
async def test_hostname_tidak_valid_menampilkan_pesan_jelas(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    await harness.click("act:os:01000000-0000-4000-9000-000000000001")
    await harness.click("act:storage:next")
    await harness.send("app_1.example.com")
    assert "Tidak berhasil" in harness.last_text()
    assert "garis bawah" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:hostname"


async def test_storage_kustom_di_luar_batas(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    await harness.click("act:os:01000000-0000-4000-9000-000000000001")
    await harness.send("3")
    assert "minimal 10 GB" in harness.last_text()

    await harness.send("banyak")
    assert "harus angka bulat" in harness.last_text()

    await harness.send("30")
    assert "Hostname" in harness.last_text()
    assert (await data_of(harness))["storage_size_gb"] == 30


async def test_ssh_key_tidak_valid_ditolak(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    await harness.click("act:os:01000000-0000-4000-9000-000000000001")
    await harness.click("act:storage:next")
    await harness.send("app-1.example.com")
    # state SSH: kirim key rusak
    await harness.send("ssh-ed25519 bukan-base64")
    assert "Tidak berhasil" in harness.last_text()
    assert "base64" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:ssh"


async def test_tombol_kembali_dari_plan_ke_zone(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:back:zone")
    assert "Pilih zone" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:zone"


async def test_tombol_kembali_dari_ringkasan_ke_ssh(harness) -> None:
    await walk_to_summary(harness)
    await harness.click("act:back:ssh")
    assert "SSH public key" in harness.last_text()
    assert await state_of(harness) == "CreateFlow:ssh"


async def test_batal_di_tengah_wizard(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:cancel")
    assert "Dibatalkan" in harness.last_text()
    assert await state_of(harness) is None


async def test_paginasi_plan(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    data_before = await data_of(harness)
    # 3 plan aktif di fixture → satu halaman; klik halaman berikut tidak tersedia
    assert data_before["page"] == 0
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Sebelumnya" not in labels


# ---------------------------------------------------------------------------
# Konfirmasi & pembuatan
# ---------------------------------------------------------------------------
async def test_konfirmasi_membuat_server_dry_run_dan_menampilkan_login(harness) -> None:
    await walk_to_summary(harness)
    await harness.click("act:create:confirm")

    text = harness.all_text()
    assert "Membuat VPS" in text
    assert "VPS siap dipakai" in text
    assert "ssh root@203.0.113." in text
    assert "Mode DRY_RUN aktif" in harness.last_text() or "DRY_RUN" in text
    assert await state_of(harness) is None

    # Server tercatat di service dry-run dan log
    assert harness.service.dry_state.count_active() == 1
    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, total = repo.list_logs(session)
    assert total == 1
    assert rows[0].action == "create_server"
    assert rows[0].status == "ok"
    assert rows[0].dry_run == 1

    # Registry server tercatat
    with harness.db.begin() as session:
        created = repo.list_created_servers(session)
    assert len(created) == 1
    assert created[0].hostname == "app-1.example.com"


async def test_pembuatan_dengan_password_menampilkan_sekali_tanpa_menyimpan(harness) -> None:
    await walk_to_summary(harness, ssh=False)
    await harness.click("act:create:confirm")

    text = harness.last_text()
    assert "Password sementara" in text
    assert "DryRun-Passw0rd!" in text

    # Password tidak tersimpan di FSM maupun log
    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, _ = repo.list_logs(session)
    assert "DryRun-Passw0rd!" not in " ".join(row.message for row in rows)


async def test_klik_dua_kali_tidak_membuat_dua_server(harness) -> None:
    """Klik kedua memakai kunci idempotensi yang sama dari state FSM."""
    await walk_to_summary(harness)
    await harness.click("act:create:confirm")

    # Simulasikan klik ganda pada pesan yang sama: state sudah dibersihkan,
    # tetapi pengguna menekan tombol lama → callback data yang sama.
    harness.reset_output()
    await harness.click("act:create:confirm")

    assert harness.service.dry_state.count_active() == 1
    from app.db import repository as repo

    with harness.db.begin() as session:
        rows, total = repo.list_logs(session)
    assert total == 1, [row.action for row in rows]
    # State sudah kosong sehingga tidak ada pembuatan kedua; bot menampilkan
    # salah satu dari: pesan sudah diproses, atau menu/detail (tanpa aksi tulis).
    assert harness.texts() == [] or "VPS siap dipakai" not in harness.all_text()


async def test_konfirmasi_ditolak_saat_kuota_penuh(harness) -> None:
    # Isi kuota sampai batas
    harness.service.settings.max_servers = 1
    await walk_to_summary(harness)
    await harness.click("act:create:confirm")
    assert "VPS siap dipakai" in harness.last_text()

    # Percobaan kedua harus ditolak dengan pesan kuota
    harness.reset_output()
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    await harness.click("act:os:01000000-0000-4000-9000-000000000002")
    await harness.click("act:storage:next")
    await harness.send("app-2.example.com")
    await harness.send(ED25519)
    await harness.click("act:create:confirm")

    assert "Batas 1 VPS" in harness.all_text()
    assert harness.service.dry_state.count_active() == 1


async def test_tidak_ada_teks_rahasia_di_pesan(harness) -> None:
    await walk_to_summary(harness)
    await harness.click("act:create:confirm")
    all_text = harness.all_text()
    assert "ucat_" not in all_text
    assert "TELEGRAM" not in all_text
    assert "UPCLOUD_API_TOKEN" not in all_text

async def test_kunci_idempotensi_mencegah_dua_pembuatan_dari_state_sama(harness) -> None:
    """Meski callback dipicu ulang dengan state yang sama, kunci mencegah duplikat."""

    await walk_to_summary(harness)
    from aiogram.fsm.storage.base import StorageKey

    key = StorageKey(bot_id=42, chat_id=111, user_id=111)
    data = await harness.storage.get_data(key)
    await harness.storage.set_state(key, "CreateFlow:confirm")
    await harness.storage.set_data(key, data)

    await harness.click("act:create:confirm")
    # Paksa kondisi klik ganda: state disiapkan lagi dengan kunci yang sama.
    await harness.storage.set_state(key, "CreateFlow:confirm")
    await harness.storage.set_data(key, data)
    await harness.click("act:create:confirm")

    assert harness.service.dry_state.count_active() == 1


# ---------------------------------------------------------------------------
# 404 saat membuat server (template/zona tidak cocok)
# ---------------------------------------------------------------------------
async def test_404_saat_membuat_menyebut_zona_dan_template(harness) -> None:
    """Pesan lama "Kemungkinan sudah dihapus" menyesatkan saat MEMBUAT VPS.

    Penyebab nyatanya: template hanya bisa di-clone di zona asalnya, atau harga
    plan tidak tersedia di zona itu.
    """
    from app.core.errors import UpCloudNotFoundError
    from tests.bot.harness import BotHarness

    # DRY_RUN harus mati agar jalur nyata (POST /server) yang diuji.
    nyata = BotHarness(
        harness.settings.model_copy(update={"dry_run": False}), harness.service, harness.db
    )
    nyata.service.settings = nyata.settings
    nyata.service.dry_run = False
    harness = nyata

    await walk_to_summary(harness)
    harness.service.client.fail(
        "POST", "/server",
        UpCloudNotFoundError(status_code=404, error_code="ZONE_DOES_NOT_EXIST"),
    )
    await harness.click("act:create:confirm")

    teks = harness.all_text()
    assert "saat membuat server" in teks
    assert "fi-hel1" in teks, "zona tidak disebut"
    assert "tidak ditemukan" in teks.lower() or "menolak" in teks.lower()
    assert "sudah dihapus" not in teks, "pesan lama masih muncul"
    assert "template" in teks.lower()


async def test_template_disaring_per_zona(harness) -> None:
    """Tombol OS hanya memuat template yang tersedia di zona terpilih."""
    from tests.conftest import load_fixture

    data = load_fixture("templates.json")
    semua = {
        item["uuid"]: item.get("zone")
        for item in data["storages"]["storage"]
        if item.get("access") == "public"
    }
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:plan:1xCPU-1GB")
    tombol = [cb for row in harness.last_markup_rows() for _l, cb in row]
    ditawarkan = {cb.split(":")[-1] for cb in tombol if cb.startswith("act:os:")}
    assert ditawarkan, "tidak ada template ditawarkan"
    for uuid in ditawarkan:
        assert semua[uuid] in (None, "fi-hel1"), (
            f"template {uuid} dari zona {semua[uuid]} ditawarkan untuk fi-hel1"
        )


# ---------------------------------------------------------------------------
# VPS yang sudah tercipta tidak boleh dilaporkan "Tidak berhasil"
# ---------------------------------------------------------------------------
def _nyata(harness):
    """Harness dengan DRY_RUN mati agar jalur nyata yang diuji."""
    from tests.bot.harness import BotHarness

    instance = BotHarness(
        harness.settings.model_copy(update={"dry_run": False}),
        harness.service,
        harness.db,
    )
    instance.service.settings = instance.settings
    instance.service.dry_run = False
    return instance


async def test_vps_yang_sudah_jadi_tidak_dilaporkan_gagal(harness) -> None:
    """Bila polling status 404 padahal VPS sudah tercipta, jangan bilang gagal.

    Pesan lama menyuruh pengguna mengulang pembuatan — hasilnya dua VPS dan
    tagihan dua kali.
    """
    from app.core.errors import UpCloudNotFoundError
    from app.upcloud.models import ServerDetail

    h = _nyata(harness)
    dibuat = {
        "server": {
            "uuid": "00aaaaaa-1111-4222-8333-444455556666",
            "title": "uji-jadi",
            "hostname": "uji-jadi.example.com",
            "zone": "fi-hel1",
            "plan": "1xCPU-1GB",
            "state": "started",
            "core_number": "1",
            "memory_amount": "1024",
            "ip_addresses": {
                "ip_address": [
                    {"access": "public", "family": "IPv4", "address": "203.0.113.55"}
                ]
            },
            "storage_devices": {
                "storage_device": [{"storage_size": 25, "type": "disk", "storage_title": "OS"}]
            },
        }
    }
    h.service.client.on("POST", "/server", dibuat)

    # Polling status selalu 404 selama masa tunggu (propagasi macet), padahal
    # VPS-nya bisa dibaca lewat get_server.
    async def poll_detail(_uuid):
        raise UpCloudNotFoundError(status_code=404, error_code="SERVER_NOT_FOUND")

    async def get_server(_uuid):
        return ServerDetail.from_api(dibuat)

    h.service.settings = h.service.settings.model_copy(
        update={"server_state_timeout_seconds": 0.05}
    )
    h.service._poll_detail = poll_detail  # type: ignore[assignment]
    h.service.get_server = get_server  # type: ignore[assignment]

    await walk_to_summary(h)
    await h.click("act:create:confirm")

    teks = h.all_text()
    assert "Tidak berhasil" not in teks
    assert "sudah jadi" in teks.lower()
    assert dibuat["server"]["uuid"][:8] in teks
    assert "203.0.113.55" in teks


async def test_polling_404_ditoleransi_sampai_batas_waktu() -> None:
    """404 saat polling bukan alasan langsung menyerah."""
    from app.core.errors import UpCloudNotFoundError
    from app.upcloud.service import UpCloudService
    from tests.conftest import FakeClient, load_fixture

    from app.core.config import get_settings

    settings = get_settings().model_copy(
        update={"upcloud_api_token": type(get_settings().upcloud_api_token)("x" * 40)}
    )
    client = FakeClient()
    svc = UpCloudService(settings, client)
    panggilan = {"n": 0}

    async def detail(_uuid):
        panggilan["n"] += 1
        if panggilan["n"] <= 2:
            raise UpCloudNotFoundError(status_code=404, error_code="SERVER_NOT_FOUND")
        server = load_fixture("servers.json")["servers"]["server"][0]
        from app.upcloud.models import ServerDetail
        return ServerDetail.from_api({"server": {**server, "state": "started"}})

    svc._poll_detail = detail  # type: ignore[assignment]
    hasil = await svc.wait_for_state("apa-saja", "started", timeout_seconds=5, interval=0)
    assert hasil.state == "started"
    assert panggilan["n"] == 3


async def test_404_menyebut_objek_yang_hilang() -> None:
    """404 tidak boleh lagi berbunyi "kemungkinan sudah dihapus" untuk semua hal."""
    from app.core.errors import error_from_response

    vps = error_from_response(404, {"error": {"error_code": "SERVER_NOT_FOUND"}})
    assert "VPS" in vps.message
    assert "sudah dihapus" not in vps.detail
    assert "/list" in vps.detail

    storage = error_from_response(404, {"error": {"error_code": "STORAGE_NOT_FOUND"}})
    assert "storage" in storage.message.lower()
    assert "template" in storage.detail.lower()


async def test_kuota_ditolak_menyebut_angka(harness) -> None:
    """Penolakan kuota menyebut jumlah VPS dan batasnya, bukan "muat ulang"."""
    from app.core.errors import QuotaExceededError

    h = _nyata(harness)
    h.service.client.fail(
        "POST", "/server", QuotaExceededError("Kuota VPS habis.", detail="Tidak ada VPS baru.")
    )
    await walk_to_summary(h)
    await h.click("act:create:confirm")

    teks = h.all_text()
    assert "Kuota VPS habis" in teks
    assert "Keadaan sekarang" in teks
    assert "VPS aktif" in teks and "dari batas" in teks
    assert "Muat ulang daftar VPS" not in teks


async def test_diagnosa_melaporkan_zone_tanpa_harga(harness) -> None:
    """`/diagnosa` menunjuk zone yang tidak punya data harga."""
    await harness.send("/diagnosa")
    teks = harness.all_text()
    assert "Diagnosa UpCloud" in teks
    assert "Zone: <b>OK</b>" in teks
    assert "Template OS: <b>OK</b>" in teks
    assert "Daftar VPS: <b>OK</b>" in teks
    # Fixture bot memakai zona yang semuanya punya harga, jadi yang diuji di
    # sini adalah struktur laporan + tidak ada kegagalan endpoint.
    assert "Semua data terbaca" in teks
    assert "GAGAL" not in teks


def test_pesan_404_lama_sudah_tidak_dipakai() -> None:
    """Kunci regresi: tidak ada 404 yang masih berbunyi "kemungkinan sudah dihapus"."""
    import inspect

    from app.core import errors

    sumber = inspect.getsource(errors)
    assert "Kemungkinan sudah dihapus. Muat ulang daftar VPS." not in sumber


async def test_404_generik_tidak_berbunyi_NOT_FOUND() -> None:
    """Kode generik `NOT_FOUND` pernah tampil sebagai "tidak menemukan NOT_FOUND".

    Pesan itu tidak memberi tahu objek apa pun; harus menjelaskan bahwa kode
    generik biasanya berarti jalur API salah.
    """
    from app.core.errors import error_from_response

    e = error_from_response(404, {"error": {"error_code": "NOT_FOUND"}})
    assert "NOT_FOUND" not in e.message
    assert "generik" in e.detail
    assert "UPCLOUD_API_BASE_URL" in e.detail


async def test_galat_membawa_jalur_api_dan_jawaban_upstream() -> None:
    """Galat harus menyebut endpoint + cuplikan jawaban agar bisa ditunjuk."""
    import httpx

    from app.core.config import get_settings
    from app.upcloud.client import UpCloudClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="404 page not found", headers={"content-type": "text/plain"})

    settings = get_settings().model_copy(
        update={"upcloud_api_token": type(get_settings().upcloud_api_token)("x" * 40)}
    )
    client = UpCloudClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.get("/server")
    except Exception as error:  # noqa: BLE001 - yang diuji isi pesannya
        assert "404 page not found" in error.detail
        assert "/server" in error.detail
    else:  # pragma: no cover
        raise AssertionError("galat tidak dilempar")
    await client.aclose()


# ---------------------------------------------------------------------------
# 190 plan: label utuh + pencarian
# ---------------------------------------------------------------------------
async def test_pencarian_plan_menemukan_lewat_nama_dan_angka() -> None:
    """`4gb` dan `2xCPU` harus menemukan plan yang sama."""
    from app.bot.handlers.create import cari_plan
    from app.upcloud.models import Plan

    plans = [
        Plan("1xCPU-1GB", 1, 1024, 25, "maxiops", 1024, "general_purpose", True),
        Plan("2xCPU-4GB", 2, 4096, 80, "maxiops", 4096, "general_purpose", True),
        Plan("8xCPU-16GB", 8, 16384, 320, "maxiops", 5120, "general_purpose", True),
        Plan("CLOUDNATIVE-2xCPU-8GB", 2, 8192, 0, "maxiops", 4096, "cloud_native", True),
    ]
    assert [p.name for p in cari_plan(plans, "4gb")] == ["2xCPU-4GB"]
    assert "2xCPU-4GB" in [p.name for p in cari_plan(plans, "2xCPU")]
    assert [p.name for p in cari_plan(plans, "8core")] == ["8xCPU-16GB"]
    assert "CLOUDNATIVE-2xCPU-8GB" in [p.name for p in cari_plan(plans, "cloudnative")]
    assert cari_plan(plans, "tidak-ada-plan-ini") == []


async def test_label_plan_tidak_disingkat() -> None:
    """Nama plan dipakai utuh: memotongnya membuat pengguna memilih plan salah."""
    from app.bot.keyboards import plans as plans_kb
    from app.upcloud.models import Plan

    plan = Plan("CLOUDNATIVE-2xCPU-8GB", 2, 8192, 0, "maxiops", 4096, "cloud_native", True)
    rows = plans_kb([plan]).inline_keyboard
    label = rows[0][0].text
    assert label.startswith("CLOUDNATIVE-2xCPU-8GB")
    assert any(btn.text.startswith("Cari plan") for row in rows for btn in row)


# ---------------------------------------------------------------------------
# Akun trial: zone terbatas
# ---------------------------------------------------------------------------
async def test_zone_trial_ditolak_dijelaskan_bukan_soal_token() -> None:
    """`ZONE_FORBIDDEN_IN_TRIAL` bukan masalah token API."""
    from app.core.errors import error_from_response

    e = error_from_response(
        403,
        {
            "error": {
                "error_code": "ZONE_FORBIDDEN_IN_TRIAL",
                "error_message": "The zone sg-sin1 is not available during trial.",
            }
        },
    )
    assert "token" not in e.message.lower()
    assert "sg-sin1" in e.message
    assert "trial" in e.detail.lower()
    assert "zone lain" in e.detail.lower()


async def test_wizard_menyembunyikan_zone_yang_terlarang_trial() -> None:
    """Zone dengan trial_allowed=no tidak ditawarkan saat akun trial."""
    from app.upcloud.models import Zone

    from app.upcloud.service import UpCloudService
    from tests.conftest import FakeClient, load_fixture

    from app.core.config import get_settings

    settings = get_settings().model_copy(
        update={"upcloud_api_token": type(get_settings().upcloud_api_token)("x" * 40)}
    )
    client = FakeClient()
    akun = load_fixture("account.json")
    akun["account"]["trial_mode"] = "1"
    client.on("GET", "/account", akun)
    client.on(
        "GET",
        "/zone",
        {
            "zones": {
                "zone": [
                    {"id": "fi-hel1", "description": "Helsinki", "public": "yes", "trial_allowed": "yes"},
                    {"id": "sg-sin1", "description": "Singapore", "public": "yes", "trial_allowed": "no"},
                    {"id": "de-fra1", "description": "Frankfurt", "public": "yes"},
                ]
            }
        },
    )
    service = UpCloudService(settings, client)
    boleh = [zone.id for zone in await service.zona_boleh_dipakai()]
    assert boleh == ["fi-hel1", "de-fra1"]
    assert Zone("sg-sin1", "Singapore", True, False).bisa_dipakai(trial=True) is False
    assert Zone("sg-sin1", "Singapore", True, False).bisa_dipakai(trial=False) is True
    # API yang tidak memberi `trial_allowed` tidak boleh ditebak: tetap ditawarkan.
    assert Zone("de-fra1", "Frankfurt", True, None).bisa_dipakai(trial=True) is True


async def test_zone_ditolak_dibuang_dari_daftar_berikutnya_cached() -> None:
    """Setelah ZONE_FORBIDDEN_IN_TRIAL, zone itu tidak ditawarkan lagi."""
    from app.core.config import get_settings
    from app.upcloud.models import Zone
    from app.upcloud.service import UpCloudService
    from tests.conftest import FakeClient, load_fixture

    settings = get_settings().model_copy(
        update={"upcloud_api_token": type(get_settings().upcloud_api_token)("x" * 40)}
    )
    client = FakeClient()
    akun = load_fixture("account.json")
    akun["account"]["trial_mode"] = "1"
    client.on("GET", "/account", akun)
    client.on(
        "GET",
        "/zone",
        {
            "zones": {
                "zone": [
                    {"id": "fi-hel1", "description": "Helsinki", "public": "yes"},
                    {"id": "sg-sin1", "description": "Singapore", "public": "yes"},
                ]
            }
        },
    )
    service = UpCloudService(settings, client)

    awal = [z.id for z in await service.zona_terverifikasi()]
    assert awal == ["fi-hel1", "sg-sin1"]

    await service.catat_zona_ditolak("sg-sin1")
    sesudah = [z.id for z in await service.zona_terverifikasi()]
    assert sesudah == ["fi-hel1"]
    # Cache yang sama dipakai pada percobaan berikutnya (tanpa request /zone baru).
    assert len([c for c in client.calls if c[1] == "/zone"]) == 1
    del Zone


async def test_ujizona_tidak_membuat_vps() -> None:
    """Uji zone memakai template UUID yang tidak ada, jadi tidak membuat VPS."""
    import inspect

    from app.bot.handlers import diagnosa

    sumber = inspect.getsource(diagnosa.cmd_uji_zona)
    assert "00000000-0000-4000-8000-000000000000" in sumber
    assert "ZONE_FORBIDDEN_IN_TRIAL" in sumber
