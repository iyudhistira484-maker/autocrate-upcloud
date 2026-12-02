"""Tes server API palsu untuk pengembangan (`scripts/mock_upcloud_api.py`).

Server ini dipakai manusia, bukan produksi, jadi yang dijaga hanya dua hal:
bentuk path sama dengan UpCloud, dan tindakan tulis benar-benar mengubah data
di memori (supaya pratinjau UI tidak "diam" saat tombol Start ditekan).
"""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest

from scripts import mock_upcloud_api as mock


@pytest.fixture(scope="module")
def server() -> str:
    mock.Handler.state = mock.State()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), mock.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    yield f"http://{host}:{port}/1.3"
    httpd.shutdown()
    httpd.server_close()


def test_endpoint_baca_melayani_fixture(server: str) -> None:
    for path, kunci in [
        ("/zone", "zones"),
        ("/plan", "plans"),
        ("/server", "servers"),
        ("/account", "account"),
        ("/storage/template", "storages_template"),
    ]:
        payload = httpx.get(f"{server}{path}", timeout=5).json()
        if path == "/storage/template":
            assert payload, path
        else:
            assert kunci in payload, (path, payload.keys())


def test_server_tidak_dikenal_404(server: str) -> None:
    respons = httpx.get(f"{server}/server/tidak-ada", timeout=5)
    assert respons.status_code == 404
    assert respons.json()["error"]["error_code"] == "SERVER_NOT_FOUND"


def test_aksi_start_mengubah_state(server: str) -> None:
    daftar = httpx.get(f"{server}/server", timeout=5).json()["servers"]["server"]
    target = daftar[0]["uuid"]
    httpx.post(f"{server}/server/{target}/stop", json={}, timeout=5)
    setelah = httpx.get(f"{server}/server/{target}", timeout=5).json()["server"]
    assert setelah["state"] == "stopped"

    httpx.post(f"{server}/server/{target}/start", json={}, timeout=5)
    lagi = httpx.get(f"{server}/server/{target}", timeout=5).json()["server"]
    assert lagi["state"] == "started"


def test_buat_dan_hapus_server(server: str) -> None:
    sebelum = len(httpx.get(f"{server}/server", timeout=5).json()["servers"]["server"])
    dibuat = httpx.post(f"{server}/server", json={"server": {"hostname": "uji-mock"}}, timeout=5)
    assert dibuat.status_code == 201
    uuid = dibuat.json()["server"]["uuid"]
    assert len(httpx.get(f"{server}/server", timeout=5).json()["servers"]["server"]) == sebelum + 1

    assert httpx.delete(f"{server}/server/{uuid}", timeout=5).status_code == 204
    assert len(httpx.get(f"{server}/server", timeout=5).json()["servers"]["server"]) == sebelum
