"""Multi-akun di dashboard: rute berprefiks akun, pemilih akun, kapasitas.

Yang dijaga: dua akun tidak boleh saling melihat data (preset, pengaturan,
server), tautan tidak boleh diam-diam berpindah akun, dan saldo kredit tidak
pernah muncul di HTML.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.crypto import TokenCipher
from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.session import Database
from app.upcloud.accounts import AccountRegistry, AccountStore
from app.web.app import build_web_app
from tests.web.conftest import PASSWORD, _csrf

KEY = "kunci-enkripsi-uji-multi-akun-32-karakter"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@pytest.fixture
def multi_db(tmp_path) -> Database:
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'multi.db'}")
    init_db(engine)
    return Database(create_session_factory(engine))


@pytest.fixture
def multi_settings(web_settings: Settings) -> Settings:
    return web_settings.model_copy(
        update={
            "multi_account_enabled": True,
            "accounts_encryption_key": SecretStr(KEY),
            "dry_run": True,
            "max_servers": 5,
        }
    )


@pytest.fixture
def store(multi_db: Database) -> AccountStore:
    return AccountStore(multi_db, TokenCipher.from_key(KEY))


@pytest.fixture
def two_accounts(store: AccountStore):
    store.create(slug="produksi", label="Produksi", token="ucat_produksi_1111", is_default=True)
    store.create(slug="lab", label="Lab", token="ucat_lab_2222")
    return store


@pytest.fixture
def multi_app(multi_settings: Settings, web_service, multi_db: Database, two_accounts, web_fake_client):
    app = build_web_app(multi_settings, service=web_service, db=multi_db)
    # Client palsu: registry tidak boleh membuka koneksi HTTP sungguhan di tes.
    app.state.registry = AccountRegistry(
        settings=multi_settings,
        store=two_accounts,
        client_factory=lambda _settings: web_fake_client,
    )
    return app


@pytest.fixture
def multi_client(multi_app):
    with TestClient(multi_app, base_url="http://testserver", follow_redirects=False) as client:
        yield client


def _login(client: TestClient) -> TestClient:
    token = _csrf(client.get("/login").text)
    response = client.post(
        "/login",
        data={"username": "admin", "password": PASSWORD, "csrf_token": token, "next_path": "/"},
    )
    assert response.status_code == 303
    return client


# ---------------------------------------------------------------------------
# Rute & pemilih akun
# ---------------------------------------------------------------------------
def test_halaman_berprefiks_akun_bisa_dibuka(multi_client) -> None:
    _login(multi_client)
    for path in ["/a/produksi/", "/a/produksi/presets", "/a/produksi/logs", "/a/produksi/settings"]:
        assert multi_client.get(path).status_code == 200, path


def test_pemilih_akun_tampil_dan_menyebut_kedua_akun(multi_client) -> None:
    _login(multi_client)
    body = multi_client.get("/a/produksi/").text
    assert "Akun UpCloud" in body
    assert "Produksi (produksi)" in body
    assert "Lab (lab)" in body


def test_akun_tidak_dikenal_tidak_membocorkan_data(multi_client) -> None:
    """Slug asing = 404, bukan diam-diam memakai akun default."""
    _login(multi_client)
    response = multi_client.get("/a/tidak-ada/")
    assert response.status_code == 404
    assert "Akun tidak ditemukan" in response.text
    assert "web-1.example.com" not in response.text


def test_akun_nonaktif_jatuh_ke_default(multi_client, two_accounts) -> None:
    _login(multi_client)
    two_accounts.update(2, is_active=False)
    multi_client.app.state.registry.invalidate(2)
    body = multi_client.get("/a/lab/").text
    # Tidak boleh menampilkan akun nonaktif sebagai akun aktif.
    assert 'value="Lab (lab)" selected' not in body


def test_tautan_nav_mempertahankan_akun(multi_client) -> None:
    _login(multi_client)
    body = multi_client.get("/a/lab/").text
    assert 'href="/a/lab/presets"' in body
    assert 'href="/a/lab/settings"' in body
    # Tidak ada tautan nav absolut yang akan keluar dari akun aktif.
    assert 'href="/presets"' not in body


def test_tautan_detail_server_mempertahankan_akun(multi_client) -> None:
    _login(multi_client)
    body = multi_client.get("/a/lab/").text
    assert "/a/lab/servers/" in body


# ---------------------------------------------------------------------------
# Isolasi data antar akun
# ---------------------------------------------------------------------------
def test_preset_terpisah_antar_akun(multi_client, multi_db) -> None:
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.create_preset(
            session,
            {
                "account_id": 2,
                "name": "preset-lab",
                "zone": "fi-hel1",
                "plan": "1xCPU-1GB",
                "template_uuid": "01000000-0000-4000-9000-000000000001",
                "template_title": "Debian",
                "storage_size_gb": 25,
                "storage_tier": "maxiops",
            },
        )
    _login(multi_client)
    assert "preset-lab" in multi_client.get("/a/lab/presets").text
    assert "preset-lab" not in multi_client.get("/a/produksi/presets").text


def test_preset_akun_lain_tidak_bisa_diubah_lewat_id(multi_client, multi_db) -> None:
    """Mengganti slug di URL tidak boleh memberi akses ke preset akun lain."""
    from app.db import repository as repo

    with multi_db.begin() as session:
        preset = repo.create_preset(
            session,
            {
                "account_id": 2,
                "name": "milik-lab",
                "zone": "fi-hel1",
                "plan": "1xCPU-1GB",
                "template_uuid": "01000000-0000-4000-9000-000000000001",
                "template_title": "Debian",
                "storage_size_gb": 25,
                "storage_tier": "maxiops",
            },
        )
        preset_id = preset.id

    _login(multi_client)
    assert multi_client.get(f"/a/lab/presets/{preset_id}/edit").status_code == 200
    # Akses silang ditolak dengan alih halaman + pesan, bukan menampilkan form.
    response = multi_client.get(f"/a/produksi/presets/{preset_id}/edit")
    assert response.status_code == 303
    assert response.headers["location"] == "/a/produksi/presets"
    follow = multi_client.get("/a/produksi/presets")
    assert "milik-lab" not in follow.text
    assert "Preset tidak ditemukan" in follow.text


def test_pengaturan_terpisah_antar_akun(multi_client, multi_db) -> None:
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.set_setting(session, "default_zone", "de-fra1", account_id=2)
        repo.set_setting(session, "default_zone", "fi-hel1", account_id=1)
    _login(multi_client)
    body_lab = multi_client.get("/a/lab/settings").text
    body_prod = multi_client.get("/a/produksi/settings").text
    assert 'value="de-fra1" selected' in body_lab
    assert 'value="fi-hel1" selected' in body_prod


# ---------------------------------------------------------------------------
# Kapasitas tanpa saldo
# ---------------------------------------------------------------------------
def test_halaman_buat_menampilkan_kapasitas_bukan_saldo(multi_client) -> None:
    _login(multi_client)
    body = multi_client.get("/a/produksi/servers/new").text
    assert "Kapasitas akun" in body
    assert "Maksimal lagi" in body
    assert 'data-capacity-plan="1xCPU-1GB"' in body
    # Saldo kredit tidak boleh muncul dalam bentuk apa pun.
    assert "42,50" not in body and "42.5" not in body
    assert "saldo" not in body.lower() or "ambang" in body.lower()


def test_kapasitas_menghitung_sisa_kuota(web_settings: Settings) -> None:
    from app.upcloud.capacity import compute_capacity
    from app.upcloud.models import AccountInfo, Plan, ServerSummary
    from datetime import datetime

    account = AccountInfo(
        username="u", credits=100, total_credits=100,
        resource_limits={"cores": 8, "memory": 8192, "storage_total": 200},
    )
    plan = Plan(
        name="2xCPU-4GB", core_number=2, memory_mb=4096, storage_size_gb=50,
        storage_tier="maxiops", public_traffic_out_gb=0, family="g", current_offering=True,
    )
    server = ServerSummary(
        uuid="a", title="s", hostname="h", zone="z", plan="2xCPU-4GB", state="started",
        core_number=2, memory_mb=4096, created_at=datetime(2026, 1, 1), license_hourly=0,
    )
    capacity = compute_capacity(
        account, [server], [plan], storage_used_gb=50, max_servers=5, storage_per_vps=50
    )
    item = capacity.for_plan("2xCPU-4GB")
    assert item is not None
    assert capacity.cores_left == 6
    assert capacity.memory_mb_left == 4096
    # dibatasi memori: 4096 sisa / 4096 per VPS = 1
    assert item.max_servers == 1


def test_kredit_di_bawah_ambang_hanya_menyembunyikan_tanpa_angka() -> None:
    from app.upcloud.capacity import compute_capacity
    from app.upcloud.models import AccountInfo, Plan

    account = AccountInfo(
        username="u", credits=1.23, total_credits=1.23,
        resource_limits={"cores": 64, "memory": 65536, "storage_total": 1000},
    )
    plan = Plan(
        name="1xCPU-1GB", core_number=1, memory_mb=1024, storage_size_gb=25,
        storage_tier="maxiops", public_traffic_out_gb=0, family="g", current_offering=True,
    )
    capacity = compute_capacity(
        account, [], [plan], storage_used_gb=0, max_servers=5, min_credits_required=5
    )
    item = capacity.for_plan("1xCPU-1GB")
    assert capacity.credit_blocked is True
    assert item.max_servers == 0
    assert "1.23" not in item.ringkas()
    assert "saldo" in item.ringkas()


# ---------------------------------------------------------------------------
# Halaman /accounts (CRUD akun)
# ---------------------------------------------------------------------------
def _post(client: TestClient, path: str, data: dict) -> object:
    token = _csrf(client.get("/accounts").text)
    return client.post(path, data={"csrf_token": token, **data})


def test_halaman_akun_menampilkan_semua_akun(multi_client) -> None:
    _login(multi_client)
    body = multi_client.get("/accounts").text
    assert "Akun terdaftar" in body
    assert "Produksi" in body and "Lab" in body
    assert "ucat_…" in body or "…" in body


def test_tambah_akun_lewat_web(multi_client, multi_db) -> None:
    _login(multi_client)
    response = _post(
        multi_client,
        "/accounts",
        {"slug": "staging", "label": "Staging", "token": "ucat_staging_3333", "is_active": "on"},
    )
    assert response.status_code == 303
    body = multi_client.get("/accounts").text
    assert "Staging" in body
    # Token tidak boleh muncul utuh di HTML.
    assert "ucat_staging_3333" not in body
    # Akun baru bisa langsung dibuka lewat URL-nya.
    assert multi_client.get("/a/staging/").status_code == 200


def test_tambah_akun_tanpa_token_ditolak(multi_client) -> None:
    _login(multi_client)
    response = _post(multi_client, "/accounts", {"slug": "kosong", "label": "Kosong", "token": ""})
    assert response.status_code == 422
    assert "Token API wajib diisi" in response.text


def test_slug_duplikat_ditolak(multi_client) -> None:
    _login(multi_client)
    response = _post(
        multi_client, "/accounts", {"slug": "lab", "label": "Lab 2", "token": "ucat_lab_9999"}
    )
    assert response.status_code == 422
    assert "sudah dipakai" in response.text


def test_uji_token_mencatat_hasil(multi_client, two_accounts) -> None:
    _login(multi_client)
    response = _post(multi_client, "/accounts/2/check", {})
    assert response.status_code == 303
    assert "Token diterima UpCloud" in multi_client.get("/accounts").text


def test_nonaktifkan_akun_mengalihkan_ke_default(multi_client, two_accounts) -> None:
    _login(multi_client)
    response = _post(multi_client, "/accounts/2", {"label": "Lab", "is_active": ""})
    assert response.status_code == 303
    # Akun nonaktif hilang dari pemilih akun.
    body = multi_client.get("/a/produksi/").text
    assert "Lab (lab)" not in body


def test_tidak_ada_coroutine_require_account_yang_tak_dijalankan(multi_client, recwarn) -> None:
    """Regresi: `require_account` async dulu dipanggil tanpa `await`."""
    _login(multi_client)
    multi_client.get("/accounts")
    assert not [w for w in recwarn if "never awaited" in str(w.message)]


def test_akun_terakhir_tidak_bisa_dihapus(multi_client, two_accounts) -> None:
    _login(multi_client)
    assert _post(multi_client, "/accounts/2/delete", {}).status_code == 303
    response = _post(multi_client, "/accounts/1/delete", {})
    assert response.status_code == 303
    follow = multi_client.get("/accounts")
    assert "Akun terakhir tidak bisa dihapus" in follow.text


def test_halaman_akun_butuh_login(multi_client) -> None:
    response = multi_client.get("/accounts")
    assert response.status_code == 303
    assert "/login" in response.headers["location"]


def test_halaman_akun_menjelaskan_bila_multi_akun_belum_aktif(client) -> None:
    """Tanpa ACCOUNTS_ENCRYPTION_KEY, halaman akun menjelaskan, bukan 500."""
    # Fixture `client` sudah login (lihat tests/web/conftest.py).
    response = client.get("/accounts")
    assert response.status_code == 200
    assert "Multi-akun belum diaktifkan" in response.text
    assert "ACCOUNTS_ENCRYPTION_KEY" in response.text


def test_url_lama_dialihkan_ke_akun_bawaan(multi_client) -> None:
    _login(multi_client)
    # Akun DB harus terbaca sebagai akun aktif oleh middleware.
    assert multi_client.app.state.registry.default_slug() == "produksi"
    for path in ["/", "/presets", "/settings", "/logs"]:
        response = multi_client.get(path)
        assert response.status_code == 307, path
        assert response.headers["location"] == f"/a/produksi{path}"


def test_url_lama_dengan_query_dipertahankan(multi_client) -> None:
    _login(multi_client)
    response = multi_client.get("/?q=web")
    assert response.status_code == 307
    assert response.headers["location"] == "/a/produksi/?q=web"


def test_login_dan_healthz_tidak_dialihkan(multi_client) -> None:
    assert multi_client.get("/login").status_code == 200
    assert multi_client.get("/healthz").status_code == 200


def test_halaman_akun_tidak_ikut_prefiks(multi_client) -> None:
    """/accounts adalah halaman global: tidak boleh dialihkan ke prefiks akun."""
    _login(multi_client)
    assert multi_client.get("/accounts").status_code == 200


def test_post_url_lama_tidak_dialihkan_ke_prefiks(multi_client) -> None:
    """POST tanpa prefiks tetap ditolak (bukan dialihkan) agar tidak salah akun."""
    _login(multi_client)
    token = _csrf(multi_client.get("/a/produksi/presets/new").text)
    response = multi_client.post("/presets", data={"csrf_token": token, "name": "x"})
    assert response.status_code != 307


# ---------------------------------------------------------------------------
# Regresi: bug yang ditemukan saat audit Tahap 2
# ---------------------------------------------------------------------------
def _create_lab_preset(multi_db) -> int:
    from app.db import repository as repo

    with multi_db.begin() as session:
        preset = repo.create_preset(
            session,
            {
                "account_id": 2,
                "name": "preset-lab",
                "zone": "de-fra1",
                "plan": "2xCPU-4GB",
                "template_uuid": "01000000-0000-4000-9000-000000000001",
                "template_title": "Debian",
                "storage_size_gb": 50,
                "storage_tier": "maxiops",
            },
        )
        return int(preset.id)


def test_preset_akun_sendiri_bisa_dipakai(multi_client, multi_db) -> None:
    """Bug: `?preset=` selalu membaca akun bawaan, jadi preset akun sendiri
    selalu 'tidak ditemukan'."""
    preset_id = _create_lab_preset(multi_db)
    _login(multi_client)
    body = multi_client.get(f"/a/lab/servers/new?preset={preset_id}").text
    assert "Preset tidak ditemukan" not in body
    assert 'value="de-fra1" selected' in body
    assert 'value="2xCPU-4GB" selected' in body


def test_preset_akun_lain_tidak_bisa_dipakai_lewat_query(multi_client, multi_db) -> None:
    """Preset akun 2 tidak boleh mengisi form akun 1."""
    preset_id = _create_lab_preset(multi_db)
    _login(multi_client)
    body = multi_client.get(f"/a/produksi/servers/new?preset={preset_id}").text
    assert "Preset tidak ditemukan" in body
    assert 'value="de-fra1" selected' not in body


def _valid_create_form(html: str) -> dict[str, str]:
    import re

    template = re.search(
        r'<select class="select" id="template_uuid"[^>]*>\s*<option value="([^"]+)"', html
    )
    return {
        "csrf_token": _csrf(html),
        "form_id": re.search(r'name="form_id" value="([^"]+)"', html).group(1),
        "idempotency_key": re.search(r'name="idempotency_key" value="([^"]+)"', html).group(1),
        "zone": "fi-hel1",
        "plan": "1xCPU-1GB",
        "template_uuid": template.group(1),
        "hostname": "audit-akun.example.com",
        "storage_size_gb": "25",
        "login_mode": "password",
        "ssh_public_keys": "",
    }


def test_redirect_setelah_membuat_tetap_di_akun(multi_client) -> None:
    """Bug: POST /a/lab/servers mengalihkan ke /servers/jobs/… (akun bawaan)."""
    _login(multi_client)
    form = _valid_create_form(multi_client.get("/a/lab/servers/new").text)
    response = multi_client.post("/a/lab/servers", data=form)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/a/lab/servers/jobs/"), response.headers["location"]


DETAIL_UUID = "00a1b2c3-d4e5-4f60-8a7b-0123456789ab"


def test_aksi_pada_halaman_detail_tetap_di_akun(multi_client) -> None:
    _login(multi_client)
    uuid = DETAIL_UUID
    detail = multi_client.get(f"/a/lab/servers/{uuid}").text
    token = _csrf(detail)
    response = multi_client.post(f"/a/lab/servers/{uuid}/power", data={"csrf_token": token, "action": "restart"})
    assert response.status_code == 303
    assert response.headers["location"] == f"/a/lab/servers/{uuid}"


def test_logout_dari_halaman_berprefiks_berfungsi(multi_client) -> None:
    """Bug: form keluar memakai /a/{slug}/logout yang tidak pernah terdaftar."""
    _login(multi_client)
    page = multi_client.get("/a/lab/").text
    assert 'action="/logout"' in page
    response = multi_client.post("/logout", data={"csrf_token": _csrf(page)})
    assert response.status_code == 303
    assert multi_client.get("/a/lab/").status_code == 303  # kembali ke login


def test_setelan_akun_lain_tidak_mempengaruhi_form_buat(multi_client, multi_db) -> None:
    """Bug: preferensi form dibaca tanpa account_id sehingga lintas akun."""
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.set_setting(session, "default_zone", "sg-sin1", account_id=2)
        repo.set_setting(session, "default_zone", "de-fra1", account_id=1)
    _login(multi_client)
    assert 'value="sg-sin1" selected' in multi_client.get("/a/lab/servers/new").text
    assert 'value="de-fra1" selected' in multi_client.get("/a/produksi/servers/new").text


def test_log_terpisah_per_akun(multi_client, multi_db) -> None:
    """Bug: halaman Log menampilkan aktivitas semua akun."""
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.add_log(
            session, actor_kind="web", actor_id="admin", action="create_server",
            target_label="rahasia-produksi", message="x", account_id=1,
        )
        repo.add_log(
            session, actor_kind="web", actor_id="admin", action="create_server",
            target_label="punya-lab", message="x", account_id=2,
        )
    _login(multi_client)
    lab = multi_client.get("/a/lab/logs").text
    assert "punya-lab" in lab
    assert "rahasia-produksi" not in lab


def test_log_aktivitas_tercatat_di_akun_yang_benar(multi_client, multi_db) -> None:
    """Log preset yang dibuat di akun lab harus ber-account_id 2."""
    from sqlalchemy import select

    from app.db.models import ActivityLog

    _login(multi_client)
    page = multi_client.get("/a/lab/presets/new").text
    token = _csrf(page)
    multi_client.post(
        "/a/lab/presets",
        data={
            "csrf_token": token,
            "name": "preset-log-lab",
            "zone": "fi-hel1",
            "plan": "1xCPU-1GB",
            "template_uuid": "01000000-0000-4000-9000-000000000001",
            "storage_size_gb": "25",
            "notes": "",
        },
    )
    with multi_db.begin() as session:
        rows = session.scalars(
            select(ActivityLog).where(ActivityLog.action == "create_preset")
        ).all()
    assert rows and all(row.account_id == 2 for row in rows)


def test_klik_ganda_di_akun_berprefiks_tidak_membuat_dua_job(multi_client, multi_app) -> None:
    """Regresi kritis: PK idempotensi kini (account_id, key).

    Sebelum diperbaiki, `session.get(IdempotencyKey, key)` melempar
    InvalidRequestError sehingga proteksi klik ganda tidak berjalan sama sekali.
    """
    _login(multi_client)
    form = _valid_create_form(multi_client.get("/a/lab/servers/new").text)
    first = multi_client.post("/a/lab/servers", data=form)
    second = multi_client.post("/a/lab/servers", data=form)
    assert first.status_code == 303 and second.status_code == 303
    assert first.headers["location"] == second.headers["location"]
    # Kedua request menunjuk job yang sama (bukan dua job berbeda).
    key = first.headers["location"].rsplit("/", 1)[-1]
    assert multi_app.state.flows.get(key) is not None


def test_kunci_idempotensi_terpisah_antar_akun(multi_db) -> None:
    """Kunci yang sama di dua akun adalah dua aksi berbeda."""
    from app.db import repository as repo

    with multi_db.begin() as session:
        _, exists_a = repo.begin_idempotent_action(
            session, key="kunci-sama", actor_kind="web", actor_id="admin", account_id=1
        )
    with multi_db.begin() as session:
        _, exists_b = repo.begin_idempotent_action(
            session, key="kunci-sama", actor_kind="web", actor_id="admin", account_id=2
        )
    assert exists_a is False
    assert exists_b is False


def test_mode_tunggal_menyembunyikan_menu_dan_form_akun(client) -> None:
    """Tanpa MULTI_ACCOUNT_ENABLED, halaman akun hanya menjelaskan cara aktifkan."""
    body = client.get("/accounts").text
    assert "Multi-akun belum diaktifkan" in body
    assert 'name="token"' not in body
    assert 'href="/accounts"' not in client.get("/").text


def test_job_akun_lain_tidak_bisa_dibuka(multi_client) -> None:
    """Bug: job hanya diperiksa per aktor, bukan per akun."""
    _login(multi_client)
    form = _valid_create_form(multi_client.get("/a/lab/servers/new").text)
    location = multi_client.post("/a/lab/servers", data=form).headers["location"]
    key = location.rsplit("/", 1)[-1]

    opened = multi_client.get(f"/a/produksi/servers/jobs/{key}")
    assert opened.status_code == 303
    assert "audit-akun.example.com" not in opened.text

    polled = multi_client.get(f"/a/produksi/servers/jobs/{key}/status")
    assert "audit-akun.example.com" not in polled.text
    assert "Proses tidak ditemukan" in polled.text

    # Akun pemilik tetap bisa membukanya.
    assert multi_client.get(location).status_code == 200


def test_kunci_idempotensi_akun_lain_tidak_mengalihkan_ke_job_akun_lain(multi_client) -> None:
    """Bug: key milik akun lain melempar pengguna ke job akun lain."""
    _login(multi_client)
    lab_form = _valid_create_form(multi_client.get("/a/lab/servers/new").text)
    lab_job = multi_client.post("/a/lab/servers", data=lab_form).headers["location"]

    prod_form = _valid_create_form(multi_client.get("/a/produksi/servers/new").text)
    prod_form["idempotency_key"] = lab_form["idempotency_key"]
    response = multi_client.post("/a/produksi/servers", data=prod_form)
    assert response.status_code == 303
    assert response.headers["location"] != lab_job
    assert response.headers["location"].startswith("/a/produksi/servers/jobs/")


def test_kuota_storage_dari_api_dibaca_sebagai_mib() -> None:
    """`resource_limits.storage_total` satuannya MiB (dokumentasi API 1.3)."""
    from datetime import datetime

    from app.upcloud.capacity import compute_capacity
    from app.upcloud.models import AccountInfo, Plan, ServerSummary

    # 204800 MiB = 200 GiB. Bila salah dibaca sebagai GB, batas storage
    # tampak 204800 GB dan tidak pernah membatasi apa pun.
    account = AccountInfo(
        username="u", credits=100, total_credits=100,
        resource_limits={"cores": 64, "memory": 65536, "storage_total": 204800},
    )
    plan = Plan(
        name="1xCPU-1GB", core_number=1, memory_mb=1024, storage_size_gb=50,
        storage_tier="maxiops", public_traffic_out_gb=0, family="g", current_offering=True,
    )
    server = ServerSummary(
        uuid="a", title="s", hostname="h", zone="z", plan="1xCPU-1GB", state="started",
        core_number=1, memory_mb=1024, created_at=datetime(2026, 1, 1), license_hourly=0,
    )
    capacity = compute_capacity(
        account, [server], [plan], storage_used_gb=150, max_servers=50, storage_per_vps=50
    )
    assert capacity.storage_gb_total == 200
    # sisa 50 GB / 50 GB per VPS = 1
    assert capacity.for_plan("1xCPU-1GB").max_servers == 1


def test_form_preset_mengirim_ke_akun_yang_sedang_aktif(multi_client) -> None:
    """Bug: action form ditulis harfiah `/presets` sehingga POST dari /a/lab/
    tersimpan di akun default."""
    _login(multi_client)
    body = multi_client.get("/a/lab/presets/new").text
    actions = [
        a
        for a in re.findall(r'<form[^>]+action="([^"]*)"', body)
        if not a.startswith(("/logout", "/login", "/accounts"))
    ]
    assert actions, "form preset tidak ditemukan"
    # `/a/lab` (pemilih akun) dan `/a/lab/presets` (form) sama-sama benar.
    assert all(a == "/a/lab" or a.startswith("/a/lab/") for a in actions), actions
    assert "/a/lab/presets" in actions


def test_semua_aksi_form_dan_progress_berprefiks_akun(multi_client) -> None:
    """Tidak boleh ada action/URL job absolut yang diam-diam pindah akun."""
    _login(multi_client)
    boleh_global = ("/login", "/logout", "/accounts")
    for path in ["/a/lab/", "/a/lab/servers/new", "/a/lab/presets", "/a/lab/presets/new",
                 "/a/lab/settings", "/a/lab/logs"]:
        body = multi_client.get(path).text
        for action in re.findall(r'<form[^>]+action="([^"]*)"', body):
            if action.startswith(boleh_global):
                continue
            assert action.startswith("/a/lab"), (path, action)
        for url in re.findall(r'data-progress-url="([^"]*)"', body):
            assert url.startswith("/a/lab"), (path, url)


def test_post_ke_presets_new_tidak_jatuh_ke_rute_detail(multi_client) -> None:
    _login(multi_client)
    form = {"csrf_token": _csrf(multi_client.get("/a/lab/presets/new").text), "name": "x"}
    response = multi_client.post("/a/lab/presets/new", data=form)
    assert response.status_code == 303
    assert response.headers["location"] == "/a/lab/presets/new"
    # Halaman tujuan tetap HTML, bukan JSON 422 dari rute detail.
    assert multi_client.get(response.headers["location"]).status_code == 200


def test_atribusi_pembuat_tidak_diambil_dari_akun_lain(multi_db) -> None:
    """Detail server akun B tidak boleh menampilkan pembuat dari baris akun A."""
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.register_created_server(
            session, account_id=1, uuid="dry-sama", title="a", hostname="a.example.com",
            zone="fi-hel1", plan="1xCPU-1GB", template_uuid="t", storage_size_gb=25,
            actor_kind="web", actor_id="admin",
        )
    with multi_db.begin() as session:
        assert repo.get_created_server(session, "dry-sama", account_id=1) is not None
        assert repo.get_created_server(session, "dry-sama", account_id=2) is None


def test_vps_stopped_tidak_memakai_kuota_tapi_tetap_memakai_slot() -> None:
    """Keputusan produk: kuota core/memori hanya dari VPS berjalan.

    VPS `stopped` tidak memakai kuota core/memori akun, tetapi tetap dihitung
    terhadap MAX_SERVERS karena VPS-nya masih ada.
    """
    from datetime import datetime

    from app.upcloud.capacity import compute_capacity
    from app.upcloud.models import AccountInfo, Plan, ServerSummary

    account = AccountInfo(
        username="u", credits=100, total_credits=100,
        resource_limits={"cores": 2, "memory": 2048, "storage_total": 51200},
    )
    plan = Plan(
        name="1xCPU-1GB", core_number=1, memory_mb=1024, storage_size_gb=25,
        storage_tier="maxiops", public_traffic_out_gb=0, family="g", current_offering=True,
    )

    def server(uuid: str, state: str) -> ServerSummary:
        return ServerSummary(
            uuid=uuid, title=uuid, hostname=f"{uuid}.example.com", zone="fi-hel1",
            plan="1xCPU-1GB", state=state, core_number=2, memory_mb=4096,
            created_at=datetime(2026, 1, 1), license_hourly=0,
        )

    kapasitas = compute_capacity(
        account, [server("a", "stopped"), server("b", "stopped")], [plan],
        storage_used_gb=0, max_servers=5,
    )
    assert kapasitas.cores_used == 0
    assert kapasitas.memory_mb_used == 0
    # 2 core sisa -> 2 VPS 1xCPU; slot juga tersisa 3.
    assert kapasitas.for_plan("1xCPU-1GB").max_servers == 2

    # Dua VPS berjalan memakai seluruh kuota.
    penuh = compute_capacity(
        account, [server("a", "started"), server("b", "maintenance")], [plan],
        storage_used_gb=0, max_servers=5,
    )
    assert penuh.cores_used == 4
    assert penuh.for_plan("1xCPU-1GB").max_servers == 0

    # MAX_SERVERS tetap menghitung VPS stopped: 4 stopped + batas 5 -> sisa 1.
    slot = compute_capacity(
        account, [server(str(i), "stopped") for i in range(4)], [plan],
        storage_used_gb=0, max_servers=5,
    )
    assert slot.for_plan("1xCPU-1GB").max_servers == 1


# ---------------------------------------------------------------------------
# Log lintas akun
# ---------------------------------------------------------------------------
def _seed_log(multi_db, account_id: int, message: str, *, actor_id: str = "admin") -> None:
    from app.db import repository as repo

    with multi_db.begin() as session:
        repo.add_log(
            session,
            actor_kind="web",
            actor_id=actor_id,
            action="create_server",
            status="ok",
            target_type="server",
            target_label=message,
            message=message,
            account_id=account_id,
        )


def test_log_bawaan_hanya_akun_aktif(multi_client, multi_db) -> None:
    """Tanpa parameter, halaman Log tidak boleh membocorkan akun lain."""
    _seed_log(multi_db, 1, "milik-produksi.example.com")
    _seed_log(multi_db, 2, "milik-lab.example.com")
    _login(multi_client)

    body = multi_client.get("/a/lab/logs").text
    assert "milik-lab.example.com" in body
    assert "milik-produksi.example.com" not in body
    # Pilihan "semua akun" tersedia karena multi-akun aktif.
    assert 'value="semua"' in body


def test_log_lintas_akun_menampilkan_semua_dengan_penanda(multi_client, multi_db) -> None:
    _seed_log(multi_db, 1, "milik-produksi.example.com")
    _seed_log(multi_db, 2, "milik-lab.example.com")
    _login(multi_client)

    body = multi_client.get("/a/lab/logs?akun=semua").text
    assert "milik-lab.example.com" in body
    assert "milik-produksi.example.com" in body
    assert "Tampilan lintas akun" in body
    # Setiap baris diberi nama akunnya.
    assert 'class="log-account"' in body
    assert "Produksi" in body


def test_log_filter_akun_lain_lewat_slug(multi_client, multi_db) -> None:
    _seed_log(multi_db, 1, "milik-produksi.example.com")
    _seed_log(multi_db, 2, "milik-lab.example.com")
    _login(multi_client)

    body = multi_client.get("/a/lab/logs?akun=produksi").text
    assert "milik-produksi.example.com" in body
    assert "milik-lab.example.com" not in body


def test_log_slug_tidak_dikenal_kembali_ke_akun_aktif(multi_client, multi_db) -> None:
    """URL aneh tidak boleh berubah menjadi "semua akun" tanpa sengaja."""
    _seed_log(multi_db, 1, "milik-produksi.example.com")
    _seed_log(multi_db, 2, "milik-lab.example.com")
    _login(multi_client)

    body = multi_client.get("/a/lab/logs?akun=tidak-ada").text
    assert "milik-lab.example.com" in body
    assert "milik-produksi.example.com" not in body
    assert "Tampilan lintas akun" not in body


def test_log_lintas_akun_menjaga_filter_lain(multi_client, multi_db) -> None:
    _seed_log(multi_db, 1, "cari-ini.example.com")
    _seed_log(multi_db, 2, "cari-ini.example.com")
    _seed_log(multi_db, 2, "bukan-target.example.com")
    _login(multi_client)

    body = multi_client.get("/a/lab/logs?akun=semua&q=cari-ini").text
    assert body.count('class="log-row"') == 2
    assert "bukan-target.example.com" not in body


def test_log_hanya_dua_akun_saja_tanpa_duplikat(multi_client, multi_db) -> None:
    """Akun aktif tidak muncul dua kali di pemilih akun."""
    _seed_log(multi_db, 2, "satu-baris.example.com")
    _login(multi_client)
    body = multi_client.get("/a/lab/logs").text
    assert body.count(">Lab (akun ini)<") <= 1


# ---------------------------------------------------------------------------
# Hapus akun yang masih punya VPS
# ---------------------------------------------------------------------------
def test_akun_dengan_vps_tercatat_tidak_bisa_dihapus(multi_client, multi_db, two_accounts) -> None:
    """Regresi: menghapus akun dulu menelan token tanpa memeriksa VPS.

    Akibatnya VPS tetap hidup dan tetap ditagih tetapi yatim (tidak bisa
    di-start/stop/hapus dari dashboard).
    """
    from app.db.models import CreatedServer

    _login(multi_client)
    akun = two_accounts.get_by_slug("lab")
    with multi_db.begin() as session:
        session.add(CreatedServer(account_id=akun.id, uuid="00aa0000-0000-4000-8000-0000000000ff",
                                  hostname="vps-lab", zone="de-fra1", plan="1xCPU-1GB"))
        session.commit()

    assert _post(multi_client, f"/accounts/{akun.id}/delete", {}).status_code == 303
    halaman = multi_client.get("/accounts").text
    assert "masih punya 1 VPS" in halaman
    # Akun dan tokennya harus tetap ada.
    assert two_accounts.get_by_slug("lab") is not None


def test_vps_yang_sudah_dihapus_tidak_menghalangi(multi_client, multi_db, two_accounts) -> None:
    """VPS yang sudah dihancurkan (destroyed_at terisi) tidak dihitung."""
    from datetime import UTC, datetime

    from app.db.models import CreatedServer

    _login(multi_client)
    akun = two_accounts.get_by_slug("lab")
    with multi_db.begin() as session:
        session.add(CreatedServer(account_id=akun.id, uuid="00bb0000-0000-4000-8000-0000000000ff",
                                  hostname="vps-lama", destroyed_at=datetime.now(UTC)))
        session.commit()

    assert _post(multi_client, f"/accounts/{akun.id}/delete", {}).status_code == 303
    assert two_accounts.get_by_slug("lab") is None


def test_hapus_paksa_boleh_menembus_peringatan(multi_client, multi_db, two_accounts) -> None:
    """`?paksa=1` untuk kasus VPS sudah dihapus manual di hub UpCloud."""
    from app.db.models import CreatedServer

    _login(multi_client)
    akun = two_accounts.get_by_slug("lab")
    with multi_db.begin() as session:
        session.add(CreatedServer(account_id=akun.id, uuid="00cc0000-0000-4000-8000-0000000000ff",
                                  hostname="vps-hilang"))
        session.commit()

    assert _post(multi_client, f"/accounts/{akun.id}/delete?paksa=1", {}).status_code == 303
    assert two_accounts.get_by_slug("lab") is None


def test_dialog_hapus_memperingatkan_vps_tetap_ditagih(multi_client) -> None:
    """Peringatan harus ada di HTML, bukan hanya di pesan galat setelah gagal."""
    _login(multi_client)
    halaman = multi_client.get("/accounts").text
    assert "TETAP HIDUP" in halaman
    assert "TETAP DITAGIH" in halaman
    # Hapus dari dialog memakai kekuatan paksa, tetapi tetap harus mengetik slug.
    assert "/delete?paksa=1" in halaman
