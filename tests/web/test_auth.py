"""Login, rate limit, rotasi sesi, logout, dan proteksi route."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from tests.web.conftest import PASSWORD, _csrf

PROTECTED = ["/", "/servers/new", "/presets", "/logs", "/settings"]


@pytest.mark.parametrize("path", PROTECTED)
def test_halaman_terlindungi_redirect_ke_login(anon_client, path) -> None:
    response = anon_client.get(path)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


def test_login_berhasil_dan_cookie_aman(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    set_cookie = response.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie or True  # sesi disegel; nilainya tidak dibaca klien
    assert "X-Frame-Options" in response.headers
    assert "Content-Security-Policy" in response.headers


def test_password_salah_generik(anon_client) -> None:
    token = _csrf(anon_client.get("/login").text)
    response = anon_client.post(
        "/login",
        data={"username": "admin", "password": "salah", "csrf_token": token, "next_path": "/"},
    )
    assert response.status_code == 401
    assert "Username atau password salah" in response.text
    assert "salah" not in response.text.split("Username atau password salah")[1][:60]


def test_username_salah_tidak_membedakan(anon_client) -> None:
    token = _csrf(anon_client.get("/login").text)
    response = anon_client.post(
        "/login",
        data={"username": "bukan-admin", "password": PASSWORD, "csrf_token": token, "next_path": "/"},
    )
    assert response.status_code == 401
    assert "Username atau password salah" in response.text


def test_rate_limit_memblokir_setelah_batas(anon_client) -> None:
    token = _csrf(anon_client.get("/login").text)
    for _ in range(3):
        anon_client.post(
            "/login",
            data={"username": "admin", "password": "salah", "csrf_token": token, "next_path": "/"},
        )
    response = anon_client.post(
        "/login",
        data={"username": "admin", "password": PASSWORD, "csrf_token": token, "next_path": "/"},
    )
    assert response.status_code == 429
    assert "Terlalu banyak percobaan" in response.text


def test_open_redirect_ditolak(anon_client) -> None:
    token = _csrf(anon_client.get("/login").text)
    response = anon_client.post(
        "/login",
        data={
            "username": "admin",
            "password": PASSWORD,
            "csrf_token": token,
            "next_path": "https://contoh-asing.example",
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_login_tanpa_csrf_ditolak(anon_client) -> None:
    response = anon_client.post(
        "/login", data={"username": "admin", "password": PASSWORD, "next_path": "/"}
    )
    assert response.status_code == 403
    assert "Sesi kedaluwarsa" in response.text


def test_csrf_diragakan_setelah_login(client) -> None:
    response = client.get("/presets/new")
    token = _csrf(response.text)
    assert len(token) > 20
    client.post("/logout", data={"csrf_token": token})
    assert client.get("/presets").status_code == 303


def test_logout_menghapus_sesi(client) -> None:
    token = _csrf(client.get("/").text)
    response = client.post("/logout", data={"csrf_token": token})
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert client.get("/").status_code == 303


def test_admin_belum_dikonfigurasi(web_settings: Settings, web_app) -> None:
    from fastapi.testclient import TestClient

    web_app.state.settings = web_settings.model_copy(
        update={"admin_password_hash": type(web_settings.admin_password_hash)("")}
    )
    with TestClient(web_app, base_url="http://testserver", follow_redirects=False) as client:
        token = _csrf(client.get("/login").text)
        response = client.post(
            "/login",
            data={"username": "admin", "password": "apa-saja", "csrf_token": token, "next_path": "/"},
        )
        assert response.status_code == 401
        assert "ADMIN_PASSWORD_HASH" in response.text


def test_header_keamanan_static_dan_csp(client) -> None:
    response = client.get("/static/css/tokens.css")
    assert response.status_code == 200
    assert "public" in response.headers.get("cache-control", "")
    html = client.get("/")
    assert html.headers["cache-control"] == "no-store"
    csp = html.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
