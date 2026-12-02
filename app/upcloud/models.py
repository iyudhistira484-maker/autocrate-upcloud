"""Model data UpCloud.

Model di sini adalah bentuk yang sudah **dinormalisasi** dari respons API:
angka yang dikirim sebagai string diubah ke int, `created` (Unix epoch) diubah
ke datetime UTC, dan objek bersarang dirapikan. Layanan memakai model ini,
bukan dict mentah.

Sumber bentuk respons: docs/UPCLOUD-API.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

ServerState = Literal["started", "stopped", "maintenance", "error", "pending_delete"]
StorageTier = Literal["maxiops", "standard", "hdd"]
SERVER_STATES: tuple[str, ...] = ("started", "stopped", "maintenance", "error", "pending_delete")
STORAGE_TIERS: tuple[str, ...] = ("maxiops", "standard", "hdd")


def _as_int(value: Any, default: int = 0) -> int:
    """UpCloud mengirim sebagian angka sebagai string."""
    if value is None or value == "":
        return default
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_yes(value: Any) -> bool:
    return str(value).strip().lower() in {"yes", "on", "true", "1"}


def _epoch_to_datetime(value: Any) -> datetime | None:
    seconds = _as_int(value, default=-1)
    if seconds < 0:
        return None
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def _parse_datetime(value: Any) -> datetime | None:
    """`GET /storage` memakai string ISO 8601, sebagian endpoint memakai epoch."""
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        return _epoch_to_datetime(value)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


# ---------------------------------------------------------------------------
# Akun
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AccountInfo:
    username: str
    credits: float
    total_credits: float
    paid_credits: float | None = None
    debt_credits: float | None = None
    trial_mode: bool = False
    resource_limits: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "AccountInfo":
        account = payload.get("account") if isinstance(payload.get("account"), dict) else payload
        breakdown = account.get("credits_breakdown") or {}
        credits_block = breakdown.get("account_credits") or {}
        credits = _as_float(account.get("credits"))
        total = _as_float(breakdown.get("total_credits"), default=credits)
        limits_raw = account.get("resource_limits") or {}
        limits = {
            str(k): _as_int(v)
            for k, v in limits_raw.items()
            if isinstance(v, (int, float, str)) and str(v).lstrip("-").isdigit()
        }
        return cls(
            username=str(account.get("username") or ""),
            credits=credits,
            total_credits=total,
            paid_credits=_as_float(credits_block.get("paid_credits")) if "paid_credits" in credits_block else None,
            debt_credits=_as_float(credits_block.get("debt_credits")) if "debt_credits" in credits_block else None,
            trial_mode=str(account.get("trial_mode", "0")) == "1",
            resource_limits=limits,
        )


# ---------------------------------------------------------------------------
# Zone
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Zone:
    id: str
    description: str
    public: bool
    # `trial_allowed` hanya ada di API versi baru. `None` berarti API tidak
    # memberi tahu, dan bot tidak boleh menebak.
    trial_allowed: bool | None = None

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Zone":
        return cls(
            id=str(item.get("id") or ""),
            description=str(item.get("description") or item.get("id") or ""),
            public=_as_yes(item.get("public")),
            trial_allowed=(
                _as_yes(item.get("trial_allowed")) if "trial_allowed" in item else None
            ),
        )

    def bisa_dipakai(self, *, trial: bool) -> bool:
        """Apakah zone ini boleh dipilih pada mode akun saat ini.

        Akun trial ditolak UpCloud di sebagian zone
        (`ZONE_FORBIDDEN_IN_TRIAL`). Menawarkan zone itu hanya membuat
        pengguna menyelesaikan wizard lalu gagal di langkah terakhir.
        """
        if not self.public:
            return False
        if trial and self.trial_allowed is False:
            return False
        return True


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    name: str
    core_number: int
    memory_mb: int
    storage_size_gb: int
    storage_tier: str | None
    public_traffic_out_gb: int
    family: str
    current_offering: bool
    gpu_amount: int = 0
    gpu_model: str | None = None

    @property
    def memory_gb(self) -> float:
        return round(self.memory_mb / 1024, 2)

    @property
    def is_gpu(self) -> bool:
        return self.gpu_amount > 0 or self.family == "gpu"

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Plan":
        tier = item.get("storage_tier")
        return cls(
            name=str(item.get("name") or ""),
            core_number=_as_int(item.get("core_number")),
            memory_mb=_as_int(item.get("memory_amount")),
            storage_size_gb=_as_int(item.get("storage_size")),
            storage_tier=str(tier) if tier else None,
            public_traffic_out_gb=_as_int(item.get("public_traffic_out")),
            family=str(item.get("family") or "unknown"),
            current_offering=_as_yes(item.get("current_offering")),
            gpu_amount=_as_int(item.get("gpu_amount")),
            gpu_model=str(item["gpu_model"]) if item.get("gpu_model") else None,
        )


# ---------------------------------------------------------------------------
# Template storage (OS)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Template:
    uuid: str
    title: str
    size_gb: int
    license_hourly: float
    state: str
    template_type: str | None = None
    zone: str | None = None

    @property
    def is_windows(self) -> bool:
        lowered = self.title.lower()
        return "windows" in lowered or "microsoft" in lowered

    @property
    def requires_license(self) -> bool:
        return self.license_hourly > 0

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "Template":
        zone = item.get("zone")
        return cls(
            uuid=str(item.get("uuid") or ""),
            title=str(item.get("title") or ""),
            size_gb=_as_int(item.get("size")),
            license_hourly=_as_float(item.get("license")),
            state=str(item.get("state") or ""),
            # `template_type` menentukan cloud-init; `type` pada API adalah
            # "template" untuk semua template sehingga tidak bisa dipakai.
            template_type=str(item["template_type"]) if item.get("template_type") else None,
            # Zona asal storage template. Bila terisi, template hanya bisa
            # di-clone di zona yang sama — inilah penyebab 404 saat membuat VPS
            # di zona yang tidak punya salinan template tersebut.
            zone=str(zone) if zone else None,
        )


# ---------------------------------------------------------------------------
# Harga
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PriceItem:
    amount: int
    price: float

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "PriceItem":
        return cls(amount=max(_as_int(item.get("amount"), default=1), 1), price=_as_float(item.get("price")))


@dataclass(frozen=True)
class ZonePriceBook:
    """Harga per zone. Kunci = nama item dari API (`server_core`, `storage_maxiops`, ...)."""

    zone: str
    items: dict[str, PriceItem]

    def get(self, name: str) -> PriceItem | None:
        return self.items.get(name)


@dataclass(frozen=True)
class PriceBook:
    currency: str
    zones: dict[str, ZonePriceBook] = field(default_factory=dict)
    # Penanda bahwa bentuk respons di luar skema yang diketahui (mis. tanpa `name`).
    degraded: bool = False

    def zone(self, zone_id: str) -> ZonePriceBook | None:
        return self.zones.get(zone_id)

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "PriceBook":
        prices = payload.get("prices") if isinstance(payload.get("prices"), dict) else {}
        currency = str(prices.get("currency") or "")
        zones: dict[str, ZonePriceBook] = {}
        degraded = False
        raw_zones = prices.get("zone")
        if isinstance(raw_zones, list):
            for raw_zone in raw_zones:
                if not isinstance(raw_zone, dict):
                    continue
                zone_name = raw_zone.get("name")
                if not isinstance(zone_name, str) or not zone_name:
                    # Bentuk tanpa nama zone tidak bisa dipakai untuk estimasi.
                    degraded = True
                    continue
                items: dict[str, PriceItem] = {}
                for key, value in raw_zone.items():
                    if key == "name" or not isinstance(value, dict):
                        continue
                    if "price" in value and "amount" in value:
                        items[key] = PriceItem.from_api(value)
                zones[zone_name] = ZonePriceBook(zone=zone_name, items=items)
        return cls(currency=currency, zones=zones, degraded=degraded)


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class IpAddress:
    address: str
    access: str
    family: str

    @property
    def is_public(self) -> bool:
        return self.access == "public"

    @property
    def is_utility(self) -> bool:
        return self.access == "utility"

    @property
    def is_private(self) -> bool:
        return self.access == "private"


@dataclass(frozen=True)
class StorageDevice:
    storage_uuid: str
    size_gb: int
    title: str
    device_type: str
    address: str | None = None


# Status VPS yang benar-benar berjalan di hypervisor dan memakai kuota akun.
RUNNING_STATES = frozenset({"started", "maintenance"})


@dataclass(frozen=True)
class ServerSummary:
    """Bentuk dari `GET /server` (daftar: tanpa IP, tanpa storage)."""

    uuid: str
    title: str
    hostname: str
    zone: str
    plan: str
    state: str
    core_number: int
    memory_mb: int
    created_at: datetime | None
    license_hourly: float
    tags: tuple[str, ...] = ()
    ipv4_out_bytes: int = 0
    ipv6_out_bytes: int = 0

    @property
    def is_active(self) -> bool:
        """VPS yang dihitung terhadap MAX_SERVERS.

        `stopped` tetap dihitung: VPS-nya ada dan memakan slot, walau tidak
        berjalan.
        """
        return self.state != "pending_delete"

    @property
    def consumes_quota(self) -> bool:
        """VPS yang memakai kuota core/memori akun.

        Kuota akun UpCloud hanya terpakai selama VPS berjalan (`started` /
        `maintenance`), jadi VPS `stopped` tidak mengurangi sisa kapasitas untuk
        membuat VPS baru. `MAX_SERVERS` tetap dihitung lewat `is_active`.
        """
        return self.state in RUNNING_STATES

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "ServerSummary":
        return cls(
            uuid=str(item.get("uuid") or ""),
            title=str(item.get("title") or ""),
            hostname=str(item.get("hostname") or ""),
            zone=str(item.get("zone") or ""),
            plan=str(item.get("plan") or ""),
            state=str(item.get("state") or ""),
            core_number=_as_int(item.get("core_number")),
            memory_mb=_as_int(item.get("memory_amount")),
            created_at=_epoch_to_datetime(item.get("created")),
            license_hourly=_as_float(item.get("license")),
            tags=_parse_tags(item.get("tags")),
            ipv4_out_bytes=_as_int(item.get("plan_ipv4_bytes")),
            ipv6_out_bytes=_as_int(item.get("plan_ipv6_bytes")),
        )


@dataclass(frozen=True)
class ServerDetail:
    uuid: str
    title: str
    hostname: str
    zone: str
    plan: str
    state: str
    core_number: int
    memory_mb: int
    created_at: datetime | None
    license_hourly: float
    ip_addresses: tuple[IpAddress, ...] = ()
    storage_devices: tuple[StorageDevice, ...] = ()
    tags: tuple[str, ...] = ()
    firewall: bool = False
    progress: int | None = None
    metadata_enabled: bool = False
    # Hanya ada pada respons pembuatan server; tidak pernah disimpan.
    one_time_password: str | None = None

    @property
    def public_ipv4(self) -> str | None:
        for ip in self.ip_addresses:
            if ip.is_public and ip.family == "IPv4":
                return ip.address
        return None

    @property
    def public_ipv6(self) -> str | None:
        for ip in self.ip_addresses:
            if ip.is_public and ip.family == "IPv6":
                return ip.address
        return None

    @property
    def primary_ip(self) -> str | None:
        return self.public_ipv4 or self.public_ipv6

    @property
    def primary_disk_gb(self) -> int:
        if not self.storage_devices:
            return 0
        return max(device.size_gb for device in self.storage_devices)

    @property
    def is_active(self) -> bool:
        return self.state != "pending_delete"

    def to_summary(self) -> ServerSummary:
        return ServerSummary(
            uuid=self.uuid,
            title=self.title,
            hostname=self.hostname,
            zone=self.zone,
            plan=self.plan,
            state=self.state,
            core_number=self.core_number,
            memory_mb=self.memory_mb,
            created_at=self.created_at,
            license_hourly=self.license_hourly,
            tags=self.tags,
        )

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "ServerDetail":
        server = payload.get("server") if isinstance(payload.get("server"), dict) else payload
        return cls(
            uuid=str(server.get("uuid") or ""),
            title=str(server.get("title") or ""),
            hostname=str(server.get("hostname") or ""),
            zone=str(server.get("zone") or ""),
            plan=str(server.get("plan") or ""),
            state=str(server.get("state") or ""),
            core_number=_as_int(server.get("core_number")),
            memory_mb=_as_int(server.get("memory_amount")),
            created_at=_epoch_to_datetime(server.get("created")),
            license_hourly=_as_float(server.get("license")),
            ip_addresses=_parse_ip_addresses(server.get("ip_addresses")),
            storage_devices=_parse_storage_devices(server.get("storage_devices")),
            tags=_parse_tags(server.get("tags")),
            firewall=_as_yes(server.get("firewall")) or str(server.get("firewall")).lower() == "on",
            progress=_as_int(server["progress"]) if server.get("progress") not in (None, "") else None,
            metadata_enabled=_as_yes(server.get("metadata")),
            one_time_password=str(server["password"]) if server.get("password") else None,
        )


def _parse_tags(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, dict):
        tags = raw.get("tag")
        if isinstance(tags, list):
            return tuple(str(t) for t in tags)
        return ()
    if isinstance(raw, list):
        return tuple(str(t) for t in raw)
    return ()


def _parse_ip_addresses(raw: Any) -> tuple[IpAddress, ...]:
    if not isinstance(raw, dict):
        return ()
    items = raw.get("ip_address")
    if not isinstance(items, list):
        return ()
    result: list[IpAddress] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        address = str(item.get("address") or "").strip()
        if not address:
            continue
        result.append(
            IpAddress(
                address=address,
                access=str(item.get("access") or "unknown"),
                family=str(item.get("family") or ("IPv6" if ":" in address else "IPv4")),
            )
        )
    return tuple(result)


def _parse_storage_devices(raw: Any) -> tuple[StorageDevice, ...]:
    if not isinstance(raw, dict):
        return ()
    items = raw.get("storage_device")
    if not isinstance(items, list):
        return ()
    result: list[StorageDevice] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        result.append(
            StorageDevice(
                storage_uuid=str(item.get("storage") or ""),
                size_gb=_as_int(item.get("storage_size")),
                title=str(item.get("storage_title") or ""),
                device_type=str(item.get("type") or "disk"),
                address=str(item["address"]) if item.get("address") else None,
            )
        )
    return tuple(result)


# ---------------------------------------------------------------------------
# Storage (dipakai untuk menghapus disk yatim bila perlu)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StorageSummary:
    uuid: str
    title: str
    size_gb: int
    state: str
    tier: str | None
    storage_type: str
    access: str
    zone: str | None = None
    created_at: datetime | None = None
    license_hourly: float = 0.0

    @classmethod
    def from_api(cls, item: dict[str, Any]) -> "StorageSummary":
        tier = item.get("tier")
        zone = item.get("zone")
        return cls(
            uuid=str(item.get("uuid") or ""),
            title=str(item.get("title") or ""),
            size_gb=_as_int(item.get("size")),
            state=str(item.get("state") or ""),
            tier=str(tier) if tier else None,
            storage_type=str(item.get("type") or ""),
            access=str(item.get("access") or ""),
            zone=str(zone) if zone else None,
            created_at=_parse_datetime(item.get("created")),
            license_hourly=_as_float(item.get("license")),
        )
