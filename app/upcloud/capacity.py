"""Berapa VPS lagi yang bisa dibuat — tanpa pernah menampilkan saldo.

Permintaan pemilik proyek: saldo kredit **tidak** ditampilkan; yang ditampilkan
adalah sisa kemampuan membuat VPS dengan spek tertentu.

Dua batas yang berbeda dan tidak boleh dicampur:

- **kuota** (`resource_limits` dari `/account`): jumlah core, memori, dan storage
  yang masih bisa dipakai akun. Ini yang dihitung dan ditampilkan.
- **uang** (kredit): hanya dipakai sebagai ambang **tersembunyi**
  (`MIN_CREDITS_REQUIRED`). Bila saldo di bawah ambang, hasilnya "tidak
  tersedia" tanpa menyebut nominal.

Karena itu kapasitas di sini adalah **batas atas** ("maksimal N"), bukan janji
bahwa pembuatan akan berhasil: UpCloud tetap bisa menolak (kredit habis, plan
tidak tersedia di zona itu). UI harus memakai kata "maksimal" dan menyertakan
catatan tersebut.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.upcloud.models import AccountInfo, Plan, ServerSummary

# Cadangan memori untuk sistem operasi tidak dihitung: `memory_amount` plan
# adalah RAM yang dialokasikan ke VPS, jadi perbandingannya langsung.
BYTES_PER_GB = 1024**3

# `resource_limits.memory` dan `.storage_total` dari `/account` satuannya **MiB**
# (dokumentasi UpCloud API 1.3 §3), sedangkan ukuran storage plan dalam GB.
MIB_PER_GIB = 1024


@dataclass(frozen=True)
class Capacity:
    """Sisa kemampuan membuat VPS untuk satu plan."""

    plan: str
    cores: int
    memory_mb: int
    storage_gb: int
    # Maksimal VPS dengan spec ini yang masih bisa dibuat.
    by_cores: int
    by_memory: int
    by_storage: int
    by_server_limit: int
    max_servers: int
    reason: str = ""

    @property
    def available(self) -> bool:
        return self.max_servers > 0 and not self.reason

    def ringkas(self) -> str:
        """Kalimat siap tampil, tanpa nominal uang."""
        if self.reason:
            return self.reason
        if self.max_servers == 0:
            return "Tidak bisa membuat VPS dengan spec ini sekarang."
        return f"Maksimal {self.max_servers} VPS lagi dengan spec ini."


@dataclass(frozen=True)
class AccountCapacity:
    """Ringkasan kapasitas satu akun."""

    items: tuple[Capacity, ...]
    cores_total: int
    cores_used: int
    memory_mb_total: int
    memory_mb_used: int
    storage_gb_total: int
    storage_gb_used: int
    servers_active: int
    servers_allowed: int
    credit_blocked: bool = False

    @property
    def cores_left(self) -> int:
        return max(self.cores_total - self.cores_used, 0)

    @property
    def memory_mb_left(self) -> int:
        return max(self.memory_mb_total - self.memory_mb_used, 0)

    @property
    def storage_gb_left(self) -> int:
        return max(self.storage_gb_total - self.storage_gb_used, 0)

    def for_plan(self, plan: str) -> Capacity | None:
        for item in self.items:
            if item.plan == plan:
                return item
        return None


def _used_resources(servers: list[ServerSummary]) -> tuple[int, int, int]:
    """Kuota core/memori yang terpakai; hanya VPS yang berjalan dihitung.

    VPS `stopped` tidak memakai kuota core/memori akun (keputusan produk), tetapi
    tetap dihitung terhadap `MAX_SERVERS` lewat `is_active`.
    """
    cores = memory = 0
    for server in servers:
        if not server.consumes_quota:
            continue
        cores += server.core_number
        memory += server.memory_mb
    # Storage per VPS tidak ada di daftar (hanya di detail); dihitung oleh
    # pemanggil yang punya data detail. Tanpa data itu, batas storage dilewati.
    return cores, memory, 0


def compute_capacity(
    account: AccountInfo,
    servers: list[ServerSummary],
    plans: list[Plan],
    *,
    storage_used_gb: int | None,
    max_servers: int,
    min_credits_required: float = 0.0,
    storage_per_vps: int | None = None,
) -> AccountCapacity:
    """Hitung kapasitas per plan.

    `storage_used_gb` dari API bila tersedia; bila `None`, batas storage tidak
    dipakai (ditandai di UI sebagai "tidak dihitung").
    """
    limits = account.resource_limits or {}
    cores_total = int(limits.get("cores") or 0)
    memory_total = int(limits.get("memory") or 0)  # MiB
    storage_total_mib = int(limits.get("storage_total") or 0)
    storage_total = storage_total_mib // MIB_PER_GIB  # GB
    cores_used, memory_used, _ = _used_resources(servers)
    active = sum(1 for server in servers if server.is_active)
    servers_left = max(max_servers - active, 0) if max_servers > 0 else 0

    # Kredit hanya dipakai sebagai ambang tersembunyi (tanpa menampilkan angka).
    credit_blocked = bool(min_credits_required) and account.credits < min_credits_required

    items: list[Capacity] = []
    for plan in plans:
        by_cores = (cores_total - cores_used) // plan.core_number if plan.core_number else 0
        by_memory = (memory_total - memory_used) // plan.memory_mb if plan.memory_mb else 0
        if storage_total and storage_used_gb is not None and storage_per_vps:
            by_storage = max(storage_total - storage_used_gb, 0) // storage_per_vps
        else:
            by_storage = by_cores  # tidak membatasi
        candidate = max(min(by_cores, by_memory, by_storage, servers_left), 0)
        reason = ""
        if credit_blocked:
            candidate = 0
            reason = "Tidak tersedia: saldo akun di bawah ambang minimum yang diizinkan."
        items.append(
            Capacity(
                plan=plan.name,
                cores=plan.core_number,
                memory_mb=plan.memory_mb,
                storage_gb=storage_per_vps or plan.storage_size_gb,
                by_cores=max(by_cores, 0),
                by_memory=max(by_memory, 0),
                by_storage=max(by_storage, 0),
                by_server_limit=servers_left,
                max_servers=candidate,
                reason=reason,
            )
        )
    return AccountCapacity(
        items=tuple(items),
        cores_total=cores_total,
        cores_used=cores_used,
        memory_mb_total=memory_total,
        memory_mb_used=memory_used,
        storage_gb_total=storage_total,
        storage_gb_used=storage_used_gb or 0,
        servers_active=active,
        servers_allowed=max_servers,
        credit_blocked=credit_blocked,
    )
