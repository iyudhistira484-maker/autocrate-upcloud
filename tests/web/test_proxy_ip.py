"""IP klien di balik reverse proxy: `X-Forwarded-For` tidak boleh bisa dipalsukan.

Bug yang dijaga: sebelumnya kode mengambil entri **paling kiri** dari header,
padahal reverse proxy menambahkan IP asli di kanan. Klien yang mengirim
`X-Forwarded-For: 10.9.9.1, 203.0.113.5` membuat aplikasi memakai `10.9.9.1`,
sehingga rate limit login bisa dilewati dengan memutar angka di header.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.web.deps import resolve_client_ip

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
WRONG_PASSWORD = "jelas-salah-123"


# ---------------------------------------------------------------------------
# Unit: aturan pemilihan alamat
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("forwarded", "expected"),
    [
        ("", "10.0.0.1"),
        ("203.0.113.5", "203.0.113.5"),
        # Entri kiri dari klien, entri kanan dari proxy -> pakai yang kanan.
        ("10.9.9.1, 203.0.113.5", "203.0.113.5"),
        ("1.2.3.4, 5.6.7.8, 203.0.113.5", "203.0.113.5"),
        ("  203.0.113.5  ", "203.0.113.5"),
        ("2001:db8::1", "2001:db8::1"),
        # Bukan alamat IP -> abaikan header, pakai koneksi langsung.
        ("bukan-ip", "10.0.0.1"),
        ("203.0.113.5, bukan-ip", "10.0.0.1"),
        (",,,", "10.0.0.1"),
    ],
)
def test_entri_kanan_yang_dipakai(forwarded: str, expected: str) -> None:
    assert resolve_client_ip("10.0.0.1", forwarded) == expected


def test_header_diabaikan_bila_proxy_tidak_dipercaya(web_settings, web_service, web_db) -> None:
    """Default `TRUSTED_PROXY_HEADERS=false`: header dari klien tidak berpengaruh."""
    settings = web_settings.model_copy(update={"trusted_proxy_headers": False})
    from app.web.app import build_web_app

    app = build_web_app(settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        body = client.get("/login").text
        token = CSRF_RE.search(body).group(1)
        # 3 percobaan diizinkan; tanpa menghiraukan header, percobaan ke-4 diblokir.
        codes = [
            client.post(
                "/login",
                data={"username": "admin", "password": WRONG_PASSWORD, "csrf_token": token},
                headers={"X-Forwarded-For": f"10.9.9.{index}, 203.0.113.5"},
            ).status_code
            for index in range(4)
        ]
    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429


def test_memutar_header_tidak_melewati_rate_limit(web_settings, web_service, web_db) -> None:
    """Dengan proxy dipercaya, entri kanan tetap sama walau entri kiri diputar."""
    settings = web_settings.model_copy(update={"trusted_proxy_headers": True})
    from app.web.app import build_web_app

    app = build_web_app(settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        body = client.get("/login").text
        token = CSRF_RE.search(body).group(1)
        codes = [
            client.post(
                "/login",
                data={"username": "admin", "password": WRONG_PASSWORD, "csrf_token": token},
                # Bagian kiri berubah tiap percobaan, bagian kanan (proxy) tetap.
                headers={"X-Forwarded-For": f"10.9.9.{index}, 203.0.113.5"},
            ).status_code
            for index in range(4)
        ]
    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429, "rate limit terlewati dengan memutar X-Forwarded-For"
