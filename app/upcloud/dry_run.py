"""Mode DRY_RUN: tidak ada satu pun perubahan ke UpCloud.

Data referensi (zone, plan, template, harga, akun) tetap dibaca dari API nyata
bila token tersedia — itu aman karena hanya GET. Yang diemulasi adalah semua
operasi tulis: pembuatan, start, stop, restart, dan hapus.

VPS virtual disimpan di memori proses dan berawalan `dry-` pada UUID. IP publik
contoh memakai rentang dokumentasi RFC 5737 (203.0.113.0/24) agar jelas bukan
server nyata. Data dry-run hilang saat proses restart; itu disengaja.
"""

from __future__ import annotations

import asyncio
import itertools
import uuid as uuidlib
from dataclasses import replace
from datetime import datetime, timezone

from app.upcloud.models import IpAddress, ServerDetail, StorageDevice

DRY_PREFIX = "dry-"
RFC5737_PREFIX = "203.0.113."
RFC1918_PRIVATE = "10.0.0."


def is_dry_uuid(value: str) -> bool:
    return value.startswith(DRY_PREFIX)


class DryRunState:
    """Penyimpan in-memory untuk VPS virtual pada mode dry-run."""

    def __init__(self) -> None:
        self._servers: dict[str, ServerDetail] = {}
        self._lock = asyncio.Lock()
        self._public_ip = itertools.count(10)
        self._private_ip = itertools.count(10)

    # ------------------------------------------------------------------ read
    def list_servers(self) -> list[ServerDetail]:
        return sorted(self._servers.values(), key=lambda s: s.title.lower())

    def get_server(self, uuid: str) -> ServerDetail | None:
        return self._servers.get(uuid)

    def find_by_hostname(self, hostname: str) -> ServerDetail | None:
        lowered = hostname.lower()
        for server in self._servers.values():
            if server.hostname.lower() == lowered:
                return server
        return None

    def count_active(self) -> int:
        return sum(1 for server in self._servers.values() if server.is_active)

    # ----------------------------------------------------------------- write
    async def create_server(
        self,
        *,
        title: str,
        hostname: str,
        zone: str,
        plan: str,
        storage_size_gb: int,
        create_password: bool,
        core_number: int = 1,
        memory_mb: int = 1024,
    ) -> ServerDetail:
        async with self._lock:
            if self.find_by_hostname(hostname) is not None:
                raise ValueError("hostname sudah dipakai pada mode dry-run")
            server = ServerDetail(
                uuid=f"{DRY_PREFIX}{uuidlib.uuid4()}",
                title=title,
                hostname=hostname,
                zone=zone,
                plan=plan,
                # Dry-run langsung `started`: tahapan menunggu tetap bisa diuji
                # dengan memanggil wait_for_state yang mengembalikan seketika.
                state="started",
                core_number=core_number,
                memory_mb=memory_mb,
                created_at=datetime.now(tz=timezone.utc),
                license_hourly=0.0,
                ip_addresses=(
                    IpAddress(address=f"{RFC5737_PREFIX}{next(self._public_ip) % 240 + 10}", access="public", family="IPv4"),
                    IpAddress(address=f"{RFC1918_PRIVATE}{next(self._private_ip) % 240 + 10}", access="private", family="IPv4"),
                ),
                storage_devices=(
                    StorageDevice(
                        storage_uuid=f"{DRY_PREFIX}{uuidlib.uuid4()}",
                        size_gb=storage_size_gb,
                        title="Operating system disk (dry-run)",
                        device_type="disk",
                        address="virtio:0",
                    ),
                ),
                one_time_password="DryRun-Passw0rd!" if create_password else None,
            )
            self._servers[server.uuid] = server
            return server

    async def set_state(self, uuid: str, state: str) -> ServerDetail:
        async with self._lock:
            server = self._servers[uuid]
            updated = replace(server, state=state)
            self._servers[uuid] = updated
            return updated

    async def delete_server(self, uuid: str) -> None:
        async with self._lock:
            self._servers.pop(uuid, None)

    # ----------------------------------------------------------------- reset
    def clear(self) -> None:
        self._servers.clear()
