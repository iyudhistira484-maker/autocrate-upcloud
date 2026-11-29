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
    """Tanpa ACCOUNTS_ENCRYPTION_KEY, halaman akun memberi pesan jelas, bukan 500."""
    # Fixture `client` sudah login (lihat tests/web/conftest.py).
    response = client.get("/accounts")
    assert response.status_code == 409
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
