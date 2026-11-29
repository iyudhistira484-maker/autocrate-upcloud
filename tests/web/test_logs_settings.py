"""Log (filter/paginasi) dan Pengaturan (akun, preferensi, cache)."""

from __future__ import annotations

import re

from tests.web.conftest import _csrf


def _seed_logs(client) -> None:
    """Buat log lewat aksi nyata: preset + buat VPS + hapus preset."""
    token = _csrf(client.get("/presets/new").text)
    client.post(
        "/presets",
        data={
            "csrf_token": token,
            "name": "Log uji",
            "zone": "fi-hel1",
            "plan": "1xCPU-1GB",
            "template_uuid": "01000000-0000-4000-9000-000000000001",
            "storage_size_gb": "25",
            "notes": "",
        },
    )


def test_log_kosong_memberi_arahan(client) -> None:
    body = client.get("/logs").text
    assert "Belum ada aktivitas" in body


def test_log_berisi_aksi_preset(client) -> None:
    _seed_logs(client)
    body = client.get("/logs").text
    assert "Buat preset" in body
    assert "web:admin" in body
    assert "Log uji" in body


def test_log_filter_status_gagal(client) -> None:
    _seed_logs(client)
    body = client.get("/logs?status=failed").text
    assert "Tidak ada log cocok filter ini" in body
    # Label aksi tetap ada di dropdown filter, tapi tidak ada baris log sama sekali.
    assert 'class="log-row"' not in body


def test_log_filter_aksi_dan_pencarian(client) -> None:
    _seed_logs(client)
    assert "Log uji" in client.get("/logs?action=create_preset").text
    assert "Log uji" in client.get("/logs?q=Log+uji").text
    assert "Tidak ada log cocok filter ini" in client.get("/logs?q=tidak-ada").text


def test_log_filter_periode(client) -> None:
    _seed_logs(client)
    assert "Log uji" in client.get("/logs?days=30").text


def test_log_periode_di_luar_daftar_diabaikan(client) -> None:
    """Nilai `days` aneh tidak boleh dipantulkan ke dropdown sebagai pilihan."""
    _seed_logs(client)
    body = client.get("/logs?days=99999").text
    assert "Log uji" in body  # tanpa filter periode
    assert 'value="99999"' not in body
    assert 'selected' not in body.split('name="days"')[1].split("</select>")[0]


def test_log_paginasi(client, web_db) -> None:
    from app.db import repository as repo

    with web_db.begin() as session:
        for index in range(30):
            repo.add_log(
                session,
                actor_kind="web",
                actor_id="admin",
                action="create_preset",
                status="ok",
                target_type="preset",
                target_id=f"p-{index}",
                target_label=f"preset-{index:02d}",
                message="uji paginasi",
                dry_run=True,
            )
    page1 = client.get("/logs").text
    assert "1–20 dari 30" in page1
    assert page1.count('class="log-row"') == 20
    page2 = client.get("/logs?page=2").text
    assert "21–30 dari 30" in page2
    assert page2.count('class="log-row"') == 10
    # Semua entri tetap terlihat walau dibagi dua halaman, tanpa duplikat.
    labels = set(re.findall(r"preset-(\d\d)", page1 + page2))
    assert labels == {f"{index:02d}" for index in range(30)}


def test_log_tidak_bisa_dihapus(client) -> None:
    _seed_logs(client)
    for method in ("post", "delete"):
        response = getattr(client, method)("/logs")
        assert response.status_code in (405, 404, 403)


def test_pengaturan_menampilkan_akun_dan_batas(client) -> None:
    body = client.get("/settings").text
    assert "contoh-user" in body
    # Saldo tidak pernah ditampilkan sebagai nominal.
    assert "USD 42,50" not in body
    assert "Cukup untuk pembuatan VPS" in body or "Di bawah ambang" in body
    assert "MAX_SERVERS" in body
    assert "Mode DRY_RUN" in body
    assert "Terisi di .env" in body  # token tidak pernah ditampilkan nilainya


def test_pengaturan_tidak_menampilkan_nilai_rahasia(client, web_settings) -> None:
    body = client.get("/settings").text
    assert web_settings.upcloud_token not in body
    assert web_settings.upcloud_token[:12] not in body
    assert "ucat_" not in body


def test_simpan_preferensi_form(client) -> None:
    token = _csrf(client.get("/settings").text)
    response = client.post(
        "/settings",
        data={
            "csrf_token": token,
            "zone": "de-fra1",
            "plan": "2xCPU-4GB",
            "template_uuid": "01000000-0000-4000-9000-000000000001",
            "storage_size_gb": "60",
        },
    )
    assert response.status_code == 303
    body = client.get("/settings").text
    assert "Preferensi form disimpan" in body
    form = client.get("/servers/new").text
    assert 'value="de-fra1" selected' in form
    assert 'value="2xCPU-4GB" selected' in form
    assert 'value="60"' in form


def test_preferensi_zone_palsu_ditolak(client) -> None:
    token = _csrf(client.get("/settings").text)
    response = client.post(
        "/settings", data={"csrf_token": token, "zone": "xx-nowhere1"}
    )
    assert response.status_code == 303
    body = client.get("/settings").text
    assert "Zone tidak tersedia" in body


def test_muat_ulang_cache(client) -> None:
    client.get("/settings")  # isi cache
    token = _csrf(client.get("/settings").text)
    response = client.post("/settings/cache/refresh", data={"csrf_token": token})
    assert response.status_code == 303
    body = client.get("/settings").text
    assert "Data referensi dimuat ulang dari UpCloud" in body
    assert "zone" in body


def test_muat_ulang_cache_gagal_dijelaskan(client, web_fake_client) -> None:
    from app.core.errors import UpCloudUnavailableError

    web_fake_client.fail("GET", "/plan", UpCloudUnavailableError(error_code="TEST"))
    token = _csrf(client.get("/settings").text)
    client.post("/settings/cache/refresh", data={"csrf_token": token})
    body = client.get("/settings").text
    assert "Gagal memuat ulang data referensi" in body


def test_pengaturan_akun_gagal_dibaca(client, web_fake_client, web_service) -> None:
    from app.core.errors import UpCloudAuthError

    web_fake_client.fail("GET", "/account", UpCloudAuthError())
    web_service.cache.invalidate("account")
    body = client.get("/settings").text
    assert "Akun tidak bisa dibaca" in body
    assert "Periksa UPCLOUD_API_TOKEN" in body


def test_aksi_pengaturan_tercatat_di_log(client) -> None:
    token = _csrf(client.get("/settings").text)
    client.post("/settings/cache/refresh", data={"csrf_token": token})
    body = client.get("/logs").text
    assert "Data referensi dimuat ulang" in body or "refresh_cache" in body


def test_halaman_tidak_dikenal_menampilkan_404_rapi(client) -> None:
    response = client.get("/halaman-tidak-ada")
    assert response.status_code == 404
    assert "Halaman tidak ditemukan" in response.text
    assert "Kembali ke daftar VPS" in response.text


def test_healthz_tersedia_tanpa_login(anon_client) -> None:
    response = anon_client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["dry_run"] is True


def test_preferensi_storage_di_bawah_minimum_ditolak(client) -> None:
    token = _csrf(client.get("/settings").text)
    client.post(
        "/settings",
        data={
            "csrf_token": token,
            "template_uuid": "01000000-0000-4000-9000-000000000001",
            "storage_size_gb": "4",
        },
    )
    body = client.get("/settings").text
    assert "minimal" in body.lower()


def test_log_label_aksi_tidak_menampilkan_snake_case(client) -> None:
    _seed_logs(client)
    body = client.get("/logs").text
    rows = body[body.find('class="log-list"') : body.find('class="pagination"')]
    assert "create_preset" not in rows
    assert "Buat preset" in rows


def test_tidak_ada_emoji_di_halaman(client) -> None:
    for path in ("/", "/servers/new", "/presets", "/logs", "/settings"):
        body = client.get(path).text
        emoji = [ch for ch in body if ord(ch) > 0x2190 and ch not in "—·…›"]
        assert not emoji, f"ada karakter dekoratif di {path}: {emoji[:5]}"


def test_css_tidak_memakai_pola_terlarang(client) -> None:
    css = client.get("/static/css/app.css").text
    # Satu-satunya gradient diizinkan adalah sapuan skeleton loading (abu netral),
    # bukan gradien dekoratif/berwarna.
    assert css.count("linear-gradient") == 1
    assert "linear-gradient(90deg, transparent, var(--surface-hover), transparent)" in css
    assert "backdrop-filter" not in css  # tanpa glassmorphism
    for color in ("#3b49be", "#ffffff", "#121312"):
        assert color not in css.lower(), "komponen tidak boleh memakai hex langsung"


def test_semua_warna_lewat_token(client) -> None:
    tokens = client.get("/static/css/tokens.css").text
    for name in ("--bg", "--text", "--accent-solid", "--danger-solid", "--focus-ring"):
        assert name in tokens


def test_healthz_menyertakan_versi_tanpa_data_rahasia(anon_client) -> None:
    payload = anon_client.get("/healthz").json()
    assert payload["status"] == "ok"
    assert payload["version"]
    # Tidak boleh membocorkan konfigurasi apa pun.
    assert not {"token", "session_secret", "database_url"} & set(payload)


def test_readyz_ok_saat_db_dapat_ditulis(anon_client) -> None:
    response = anon_client.get("/readyz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["database"] == "ok"


def test_readyz_503_saat_db_gagal_ditulis(anon_client) -> None:
    """Volume penuh / DB read-only harus terlihat sebagai belum siap, bukan 200."""
    from app.web import app as app_module

    def boom(db) -> None:
        raise RuntimeError("read-only database")

    original = app_module._touch_database
    app_module._touch_database = boom
    try:
        response = anon_client.get("/readyz")
    finally:
        app_module._touch_database = original
    assert response.status_code == 503
    assert response.json()["database"] == "error"
    assert response.json()["detail"] == "RuntimeError"
