"""CRUD preset lewat dashboard: validasi, unik, dipakai untuk membuat VPS."""

from __future__ import annotations

import re

from tests.web.conftest import _csrf

TEMPLATE = "01000000-0000-4000-9000-000000000001"


def preset_payload(client, **overrides) -> dict[str, str]:
    token = _csrf(client.get("/presets/new").text)
    payload = {
        "csrf_token": token,
        "name": "Server kecil",
        "zone": "fi-hel1",
        "plan": "1xCPU-1GB",
        "template_uuid": TEMPLATE,
        "storage_size_gb": "25",
        "notes": "untuk web statis",
    }
    payload.update(overrides)
    return payload


def test_halaman_preset_kosong(client) -> None:
    body = client.get("/presets").text
    assert "Belum ada preset" in body
    assert "/presets/new" in body


def test_buat_preset_lalu_tampil_di_daftar(client) -> None:
    response = client.post("/presets", data=preset_payload(client))
    assert response.status_code == 303
    body = client.get("/presets").text
    assert "Server kecil" in body
    assert "Debian" in body
    assert "untuk web statis" in body
    assert "Preset tidak ditemukan" not in body


def test_nama_preset_harus_unik(client) -> None:
    client.post("/presets", data=preset_payload(client))
    response = client.post("/presets", data=preset_payload(client, notes="kedua"))
    assert response.status_code == 422
    assert "sudah dipakai" in response.text


def test_nama_preset_terlalu_pendek(client) -> None:
    response = client.post("/presets", data=preset_payload(client, name="a"))
    assert response.status_code == 422
    assert "2-60 karakter" in response.text


def test_plan_harus_dari_api(client) -> None:
    response = client.post("/presets", data=preset_payload(client, plan="PLAN-KARANGAN"))
    assert response.status_code == 422
    assert "sedang ditawarkan" in response.text


def test_zone_palsu_ditolak(client) -> None:
    response = client.post("/presets", data=preset_payload(client, zone="xx-nowhere1"))
    assert response.status_code == 422
    assert "Pilih zone" in response.text


def test_storage_di_bawah_minimum_ditolak(client) -> None:
    response = client.post("/presets", data=preset_payload(client, storage_size_gb="5"))
    assert response.status_code == 422
    assert "minimal" in response.text.lower()


def test_ubah_preset(client) -> None:
    client.post("/presets", data=preset_payload(client))
    preset_id = int(re.search(r'/presets/(\d+)/edit', client.get("/presets").text).group(1))
    token = _csrf(client.get(f"/presets/{preset_id}/edit").text)
    response = client.post(
        f"/presets/{preset_id}",
        data=preset_payload(client, name="Server sedang", storage_size_gb="50", csrf_token=token),
    )
    assert response.status_code == 303
    body = client.get("/presets").text
    assert "Server sedang" in body
    assert "50 GB" in body
    assert "Server kecil" not in body


def test_ubah_preset_tidak_boleh_tabrakan_nama(client) -> None:
    client.post("/presets", data=preset_payload(client, name="Pertama"))
    client.post("/presets", data=preset_payload(client, name="Kedua"))
    ids = re.findall(r"/presets/(\d+)/edit", client.get("/presets").text)
    edit_html = client.get(f"/presets/{ids[0]}/edit").text
    own_name = re.search(r'name="name" value="([^"]*)"', edit_html).group(1)
    other_name = "Pertama" if own_name == "Kedua" else "Kedua"
    token = _csrf(edit_html)
    response = client.post(
        f"/presets/{ids[0]}",
        data=preset_payload(client, name=other_name, csrf_token=token),
    )
    assert response.status_code == 422
    assert "sudah dipakai preset lain" in response.text


def test_hapus_preset(client) -> None:
    client.post("/presets", data=preset_payload(client))
    body = client.get("/presets").text
    preset_id = re.search(r"/presets/(\d+)/delete", body).group(1)
    token = _csrf(body)
    response = client.post(f"/presets/{preset_id}/delete", data={"csrf_token": token})
    assert response.status_code == 303
    body = client.get("/presets").text
    assert "Belum ada preset" in body
    assert "Preset “Server kecil” dihapus" in body


def test_pakai_preset_mengisi_form_buat(client) -> None:
    client.post("/presets", data=preset_payload(client, storage_size_gb="40"))
    body = client.get("/presets").text
    preset_id = re.search(r"/presets/(\d+)/use", body).group(1)
    token = _csrf(body)
    response = client.post(f"/presets/{preset_id}/use", data={"csrf_token": token})
    assert response.status_code == 303
    assert response.headers["location"] == f"/servers/new?preset={preset_id}"

    form = client.get(f"/servers/new?preset={preset_id}").text
    assert 'value="fi-hel1" selected' in form
    assert 'value="1xCPU-1GB" selected' in form
    assert 'name="storage_size_gb"' in form and 'value="40"' in form
    assert "Preset “Server kecil” dimuat" in form


def test_preset_hilang_dari_form_tidak_merusak_halaman(client) -> None:
    body = client.get("/servers/new?preset=999").text
    assert "Preset tidak ditemukan" in body
    assert "Buat VPS" in body


def test_preset_tercatat_di_log(client) -> None:
    client.post("/presets", data=preset_payload(client))
    logs = client.get("/logs").text
    assert "Buat preset" in logs
    assert "Berhasil" in logs
