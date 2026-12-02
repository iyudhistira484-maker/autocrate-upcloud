"""API UpCloud palsu untuk pengembangan lokal dan preview UI.

Kenapa ada: seluruh tes memakai `respx` (tanpa jaringan), jadi tidak ada cara
menyalakan dashboard dengan **data contoh** dan melihat tampilannya di browser.
Skrip ini mengisi celah itu: server HTTP kecil yang menyajikan fixture
`tests/fixtures/api/*.json` pada bentuk path yang sama dengan UpCloud sungguhan.

Bukan untuk produksi. Ia sengaja hanya mendukung operasi baca plus beberapa
tindakan tulis di memori, cukup untuk menelusuri semua layar.

    python -m scripts.mock_upcloud_api --port 8062
    # lalu:
    UPCLOUD_API_BASE_URL=http://127.0.0.1:8062/1.3 ...
"""

from __future__ import annotations

import argparse
import copy
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "api"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class State:
    """Data contoh di memori; perubahan hilang saat server dimatikan."""

    def __init__(self) -> None:
        self.account = _load("account.json")
        self.zones = _load("zones.json")
        self.plans = _load("plans.json")
        self.templates = _load("templates.json")
        self.prices = _load("prices.json")
        self.storages = _load("storages.json")
        self.servers = _load("servers.json")
        self.detail = _load("server_detail.json")
        self.create_response = _load("server_create_response.json")

    def server_list(self) -> list[dict[str, Any]]:
        return self.servers["servers"]["server"]

    def find(self, server_uuid: str) -> dict[str, Any] | None:
        for item in self.server_list():
            if item.get("uuid") == server_uuid:
                return item
        return None


def _server_payload(server: dict[str, Any]) -> dict[str, Any]:
    detail = copy.deepcopy(server)
    detail.setdefault("hostname", detail.get("title") or "server")
    detail.setdefault("core_number", 1)
    detail.setdefault("memory_amount", 1024)
    detail.setdefault(
        "storage_devices",
        {"storage_device": [{"address": "virtio:0", "storage": "01000000-0000-4000-8000-000000000001"}]},
    )
    detail.setdefault("networking", {"interfaces": {"interface": []}})
    return {"server": detail}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: State  # diisi di main()

    # --- util -------------------------------------------------------------
    def _send(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, kode: str, pesan: str) -> None:
        self._send({"error": {"error_code": kode, "error_message": pesan}}, status)

    def log_message(self, fmt: str, *args: Any) -> None:  # ringkas di terminal
        print(f"  {fmt % args}", flush=True)

    def _body(self) -> dict[str, Any]:
        panjang = int(self.headers.get("Content-Length") or 0)
        if not panjang:
            return {}
        try:
            return json.loads(self.rfile.read(panjang))
        except json.JSONDecodeError:
            return {}

    # --- rute -------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - nama wajib dari BaseHTTPRequestHandler
        path = urlparse(self.path).path
        path = path[len("/1.3") :] if path.startswith("/1.3") else path
        bagian = [p for p in path.split("/") if p]
        st = self.state

        if path in ("/zone", "/zone/"):
            return self._send(st.zones)
        if path in ("/plan", "/plan/"):
            return self._send(st.plans)
        if path in ("/storage/template", "/storage/template/"):
            return self._send(st.templates)
        if path in ("/price", "/price/"):
            return self._send(st.prices)
        if path in ("/storage", "/storage/"):
            return self._send(st.storages)
        if path in ("/account", "/account/"):
            return self._send(st.account)
        if path in ("/server", "/server/"):
            return self._send(st.servers)
        if len(bagian) == 2 and bagian[0] == "server":
            server = st.find(bagian[1])
            if server is None:
                return self._error(404, "SERVER_NOT_FOUND", "Server tidak ada")
            if server.get("state") == "stopped" and "detail" in path.lower():
                return self._send(st.detail)
            return self._send(_server_payload(server))
        return self._error(404, "NOT_FOUND", f"path {path} tidak dikenal")

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        path = path[len("/1.3") :] if path.startswith("/1.3") else path
        bagian = [p for p in path.split("/") if p]
        st = self.state

        if path in ("/server", "/server/"):
            body = self._body()
            hostname = (body.get("server") or {}).get("hostname") or "server-baru"
            baru = copy.deepcopy(st.create_response["server"])
            baru["uuid"] = str(uuid.uuid4())
            baru["hostname"] = hostname
            baru["title"] = hostname
            st.server_list().append(baru)
            return self._send({"server": baru}, 201)

        # /server/{uuid}/{action}
        if len(bagian) == 3 and bagian[0] == "server":
            server = st.find(bagian[1])
            if server is None:
                return self._error(404, "SERVER_NOT_FOUND", "Server tidak ada")
            aksi = bagian[2]
            if aksi == "start":
                server["state"] = "started"
                return self._send({"server": server})
            if aksi in ("stop", "restart"):
                server["state"] = "stopped" if aksi == "stop" else "started"
                return self._send({"server": server})
            return self._error(400, "ACTION_NOT_SUPPORTED", aksi)
        return self._error(404, "NOT_FOUND", f"path {path} tidak dikenal")

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        path = path[len("/1.3") :] if path.startswith("/1.3") else path
        bagian = [p for p in path.split("/") if p]
        if len(bagian) == 2 and bagian[0] == "server":
            st = self.state
            server = st.find(bagian[1])
            if server is None:
                return self._error(404, "SERVER_NOT_FOUND", "Server tidak ada")
            st.servers["servers"]["server"] = [
                item for item in st.server_list() if item.get("uuid") != bagian[1]
            ]
            return self._send({}, 204)
        return self._error(404, "NOT_FOUND", f"path {path} tidak dikenal")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="API UpCloud palsu untuk pengembangan")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8062)
    args = parser.parse_args(argv)

    Handler.state = State()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"API UpCloud palsu di http://{args.host}:{args.port}/1.3", flush=True)
    print(f"  {len(Handler.state.server_list())} server contoh, 4 zona, 4 plan", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("berhenti", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
