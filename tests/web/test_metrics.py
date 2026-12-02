"""`/metrics`: hanya ada bila diminta, selalu butuh token, tanpa data pribadi.

Yang dijaga:
- tanpa `METRICS_TOKEN` atau `METRICS_ENABLED=false` → 404 (bukan terbuka),
- token salah/kosong → 401,
- path berisi UUID/angka dinormalisasi agar label tidak meledak,
- tidak ada nominal uang maupun nama server di keluaran.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.metrics import Metrik, normalisasi_path, reset_global_metrics
from app.web.app import build_web_app

TOKEN = "token-metrik-uji-1234567890"


@pytest.fixture(autouse=True)
def _metrik_bersih():
    reset_global_metrics()
    yield
    reset_global_metrics()


def _app(web_settings: Settings, web_service, web_db, *, token: str = TOKEN, aktif: bool = True):
    settings = web_settings.model_copy(
        update={
            "metrics_enabled": aktif,
            "metrics_token": SecretStr(token),
            "allowed_hosts": "testserver",
        }
    )
    return build_web_app(settings, service=web_service, db=web_db)


def test_path_dinormalisasi() -> None:
    assert normalisasi_path("/a/produksi/servers/00a1b2c3-d4e5-4f60-8a7b-0123456789ab") == (
        "/a/produksi/servers/:id"
    )
    assert normalisasi_path("/a/produksi/servers/12") == "/a/produksi/servers/:id"
    assert normalisasi_path("/") == "/"


def test_tanpa_token_endpoint_tidak_ada(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db, token="")
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/metrics").status_code == 404


def test_metrics_enabled_false_tidak_ada(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db, aktif=False)
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_tanpa_atau_token_salah_401(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db)
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get("/metrics").status_code == 401
        salah = client.get("/metrics", headers={"Authorization": "Bearer salah"})
        assert salah.status_code == 401
        assert "WWW-Authenticate" in salah.headers


def test_token_benar_mengembalikan_metrik(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db)
    with TestClient(app, base_url="http://testserver") as client:
        # Hasilkan beberapa request dulu agar ada yang dihitung.
        client.get("/login")
        client.get("/healthz")
        respons = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})

    assert respons.status_code == 200
    assert respons.headers["content-type"].startswith("text/plain")
    isi = respons.text
    assert "autocrate_http_requests_total" in isi
    assert "autocrate_build_info" in isi
    # Path yang dihitung berpola, dan /metrics sendiri tidak ikut dihitung.
    assert 'path="/login"' in isi
    assert 'path="/metrics"' not in isi


def test_metrics_tidak_dialihkan_ke_prefiks_akun(web_settings, web_service, web_db) -> None:
    """Regresi: middleware akun pernah mengalihkan /metrics ke /a/<slug>/metrics."""
    settings = web_settings.model_copy(
        update={
            "metrics_token": SecretStr(TOKEN),
            "multi_account_enabled": True,
            "accounts_encryption_key": SecretStr("kunci-enkripsi-uji-32-karakter-panjang"),
            "allowed_hosts": "testserver",
        }
    )
    app = build_web_app(settings, service=web_service, db=web_db)
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as client:
        respons = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
        assert respons.status_code == 200, respons.headers.get("location")


def test_token_lewat_query_juga_boleh(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db)
    with TestClient(app, base_url="http://testserver") as client:
        assert client.get(f"/metrics?token={TOKEN}").status_code == 200
        assert client.get("/metrics?token=salah").status_code == 401


def test_metrik_tidak_memuat_data_pribadi_atau_uang(web_settings, web_service, web_db) -> None:
    app = _app(web_settings, web_service, web_db)
    with TestClient(app, base_url="http://testserver") as client:
        client.get("/login")
        isi = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text

    huruf_kecil = isi.lower()
    for kata in ("password", "token", "ucat_", "saldo", "kredit", "usd", "usd "):
        assert kata not in huruf_kecil, kata
    # Tidak ada UUID mentah yang bocor sebagai label.
    assert not re.search(r'path="[^"]*[0-9a-f]{8}-[0-9a-f]{4}', isi)


def test_gauge_server_per_akun() -> None:
    metrik = Metrik()
    metrik.set_server_dikelola({"produksi": 3, "lab": 1})
    isi = metrik.render()[0].decode()
    assert 'autocrate_servers_managed{account="produksi"} 3.0' in isi
    assert 'autocrate_servers_managed{account="lab"} 1.0' in isi

    # scrape kedua tidak boleh menggandakan seri akun yang sudah tidak ada
    metrik.set_server_dikelola({"produksi": 2})
    isi = metrik.render()[0].decode()
    assert 'account="lab"' not in isi


def test_aksi_tercatat_dari_log_aktivitas(web_db) -> None:
    """Menulis log aktivitas juga menaikkan penghitung aksi (dipakai web + bot)."""
    from app.core.metrics import global_metrics
    from app.db.repository import add_log

    with web_db.begin() as session:
        add_log(session, actor_kind="web", actor_id="admin", action="server_start", status="ok")
        add_log(session, actor_kind="web", actor_id="admin", action="server_create", status="error")

    isi = global_metrics().render()[0].decode()
    assert 'autocrate_actions_total{action="server_start",outcome="sukses"} 1.0' in isi
    assert 'autocrate_actions_total{action="server_create",outcome="gagal"} 1.0' in isi
