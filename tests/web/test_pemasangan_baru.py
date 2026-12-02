"""Pemasangan baru: kasus yang membuat pengguna mengira aplikasi rusak.

Tiga jebakan nyata yang pernah terjadi saat menyiapkan `.env` lalu membukanya:
1. `PUBLIC_BASE_URL` https tetapi diakses lewat http → cookie `Secure` dibuang
   browser → login 403 "sesi kedaluwarsa".
2. HSTS tetap dikirim di atas http, memaksa browser mengingat https untuk host
   yang tidak punya TLS.
3. Multi-akun aktif tetapi belum ada akun → halaman 404 "Akun tidak ditemukan".
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.web.app import build_web_app
from tests.web.conftest import PASSWORD, _csrf


@pytest.fixture
def http_settings(web_settings: Settings) -> Settings:
    """Akses lewat http:// (IP:8000 atau uji lokal)."""
    return web_settings.model_copy(
        update={
            "public_base_url": "http://127.0.0.1:8000",
            "allow_insecure_http": True,
            "multi_account_enabled": True,
            "accounts_encryption_key": SecretStr("kunci-uji-pemasangan-32-karakter-panjang"),
        }
    )


def test_cookie_tidak_secure_bila_https_dimatikan(http_settings: Settings, web_service, web_db) -> None:
    app = build_web_app(http_settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver") as client:
        cookie = client.get("/login").headers.get("set-cookie", "")
    assert "secure" not in cookie.lower()


def test_hsts_tidak_dikirim_di_atas_http(http_settings: Settings, web_service, web_db) -> None:
    app = build_web_app(http_settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver") as client:
        headers = client.get("/login").headers
    assert "strict-transport-security" not in {k.lower() for k in headers}


def test_https_normal_tetap_mengirim_hsts_dan_cookie_secure(web_settings: Settings, web_service, web_db) -> None:
    """Pengamanan tidak boleh ikut melemah untuk pemasangan https yang benar."""
    settings = web_settings.model_copy(
        update={"public_base_url": "https://panel.contoh.com", "allow_insecure_http": False}
    )
    app = build_web_app(settings, service=web_service, db=web_db)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.get("/login")
    assert "strict-transport-security" in {k.lower() for k in response.headers}
    assert "secure" in response.headers.get("set-cookie", "").lower()


def test_kombinasi_https_dan_allow_insecure_dilaporkan_saat_startup(
    web_settings: Settings, web_service, web_db
) -> None:
    """Konfigurasi yang saling bertentangan harus ditolak, bukan diam."""
    settings = web_settings.model_copy(
        update={"public_base_url": "https://panel.contoh.com", "allow_insecure_http": True}
    )
    app = build_web_app(settings, service=web_service, db=web_db)
    with TestClient(app, base_url="https://testserver") as client:
        client.get("/login")  # aplikasi tetap hidup, tetapi harus ada peringatan
    masalah = settings.startup_problems()
    assert any("ALLOW_INSECURE_HTTP" in teks for teks in masalah)


def test_pemasangan_baru_mendarat_di_halaman_akun(http_settings: Settings, web_service, web_db) -> None:
    """Multi-akun aktif tanpa satu akun pun: bukan 404, tetapi diarahkan ke Akun."""
    app = build_web_app(http_settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        token = _csrf(client.get("/login").text)
        client.post("/login", data={"username": "admin", "password": PASSWORD,
                                    "csrf_token": token, "next_path": "/"})
        halaman_utama = client.get("/")
        assert halaman_utama.status_code == 303
        assert halaman_utama.headers["location"] == "/accounts"
        # Halaman Akun sendiri jangan ikut dialihkan (putaran tak berujung).
        assert client.get("/accounts").status_code == 200


def test_halaman_akun_menjelaskan_langkah_berikutnya(
    http_settings: Settings, web_service, web_db
) -> None:
    """Pengguna yang mendarat di /accounts harus tahu apa yang harus dilakukan.

    Sebelumnya halaman itu hanya berisi tabel kosong + formulir jauh di bawah,
    sehingga menu yang terus mengalihkan ke sini terbaca seperti "tidak bisa
    diklik". Sekarang ada blok penjelasan bernomor dan tautan langsung ke
    formulir.
    """
    app = build_web_app(http_settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        token = _csrf(client.get("/login").text)
        client.post("/login", data={"username": "admin", "password": PASSWORD,
                                    "csrf_token": token, "next_path": "/"})
        html = client.get("/accounts").text

    assert "Mulai di sini" in html
    assert "hub.upcloud.com" in html, "tidak ada tautan membuat token"
    assert 'id="tambah"' in html, "formulir tidak punya jangkar untuk ditautkan"
    assert "/accounts#tambah" in html, "tidak ada tautan langsung ke formulir"


def test_menu_yang_belum_berguna_disembunyikan_saat_belum_ada_akun(
    http_settings: Settings, web_service, web_db
) -> None:
    """Menu Server/Preset/Log/Pengaturan hanya menghasilkan 303 ke /accounts."""
    app = build_web_app(http_settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        token = _csrf(client.get("/login").text)
        client.post("/login", data={"username": "admin", "password": PASSWORD,
                                    "csrf_token": token, "next_path": "/"})
        html = client.get("/accounts").text

    assert 'href="/presets"' not in html
    assert 'href="/settings"' not in html
    # Jalan keluar tetap terlihat.
    assert "/accounts#tambah" in html
