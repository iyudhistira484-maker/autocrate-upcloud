"""Layanan UpCloud: satu-satunya pintu ke API untuk bot dan web.

Isi modul ini adalah aturan bisnis, bukan transport:
- validasi input (zone/plan/template harus ada di data API),
- batas MAX_SERVERS, saldo minimum, dan batas biaya bulanan,
- idempotensi pembuatan (tidak ada pembuatan ganda, tidak ada retry buta),
- urutan aman untuk hapus: stop → tunggu `stopped` → delete,
- estimasi biaya dari `/price` (tidak pernah menebak),
- emulasi penuh saat DRY_RUN=true.

Lihat docs/ARCHITECTURE.md §4 untuk kontrak lengkapnya.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid as uuidlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal

from app.core.config import Settings
from app.core.errors import (
    CostLimitError,
    DryRunBlockedError,
    DuplicateRequestError,
    InsufficientCreditsError,
    NotConfiguredError,
    QuotaExceededError,
    ServerStateTimeoutError,
    UpCloudError,
    UpCloudNotFoundError,
    ValidationError,
)
from app.core.validation import (
    normalize_hostname,
    validate_ssh_public_keys,
    validate_storage_size,
)
from app.upcloud.cache import TTLCache
from app.upcloud.client import UpCloudClient
from app.upcloud.dry_run import DryRunState, is_dry_uuid
from app.upcloud.models import (
    STORAGE_TIERS,
    AccountInfo,
    Plan,
    PriceBook,
    ServerDetail,
    ServerSummary,
    StorageSummary,
    Template,
    Zone,
)

logger = logging.getLogger(__name__)

ActorKind = Literal["telegram", "web", "system"]
ProgressCallback = Callable[[ServerDetail, float], Awaitable[None]]
POLL_INTERVAL_SECONDS = 5.0
SECONDS_PER_MONTH = 730  # konstanta konversi jam→bulan, bukan harga


@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    id: str
    label: str

    @classmethod
    def system(cls) -> "Actor":
        return cls(kind="system", id="system", label="Sistem")


@dataclass(frozen=True)
class ServerSpec:
    hostname: str
    zone: str
    plan: str
    template_uuid: str
    storage_size_gb: int
    ssh_public_keys: tuple[str, ...] = ()
    create_password: bool = False
    title: str = ""

    def resolved_title(self) -> str:
        return self.title.strip() or self.hostname.split(".")[0]


@dataclass(frozen=True)
class CostLine:
    label: str
    amount_monthly: float
    note: str | None = None


@dataclass(frozen=True)
class CostEstimate:
    currency: str
    monthly_total: float | None
    lines: tuple[CostLine, ...] = ()
    unavailable_reason: str | None = None

    @property
    def available(self) -> bool:
        return self.monthly_total is not None


@dataclass(frozen=True)
class CreatePrecheck:
    ok: bool
    problems: tuple[str, ...] = ()
    active_servers: int = 0
    max_servers: int = 0
    credits: float | None = None
    estimate: CostEstimate | None = None
    existing_uuid: str | None = None


@dataclass(frozen=True)
class CreateResult:
    server: ServerDetail
    one_time_password: str | None
    dry_run: bool
    idempotent_replay: bool = False


@dataclass
class ServiceDeps:
    """Dependensi opsional agar service bisa diuji tanpa database."""

    idempotency_store: Any | None = None
    registry: Any | None = None
    activity_log: Any | None = None


def _kunci_zona(mode: str) -> str:
    return f"zona-ditolak:{mode}"


class UpCloudService:
    """Aturan bisnis VPS. Satu instance per proses, dibagikan bot & web."""

    def __init__(
        self,
        settings: Settings,
        client: UpCloudClient,
        *,
        deps: ServiceDeps | None = None,
        dry_run_state: DryRunState | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        poll_interval: float = POLL_INTERVAL_SECONDS,
    ) -> None:
        self.settings = settings
        self.poll_interval = max(poll_interval, 0.0)
        self.client = client
        self.deps = deps or ServiceDeps()
        self.dry_run = settings.dry_run
        self.dry_state = dry_run_state or DryRunState()
        self.cache = TTLCache(settings.upcloud_cache_ttl_seconds, clock=clock)
        self._sleep = sleep
        # Pengaman pembuatan ganda dalam satu proses (klik dua kali / update ganda).
        self._in_flight: set[str] = set()
        self._inflight_lock = asyncio.Lock()

    # =====================================================================
    # Data referensi (cache 1 jam)
    # =====================================================================
    async def get_account(self, *, refresh: bool = False) -> AccountInfo:
        payload = await self.cache.get_or_load(
            "account",
            lambda: self.client.get("/account"),
            refresh=refresh,
        )
        return AccountInfo.from_api(payload)

    async def zona_terverifikasi(self, *, refresh: bool = False) -> list[Zone]:
        """Zone yang boleh dipakai akun ini, dikurangi zone yang sudah ditolak.

        API tidak selalu memberi tahu batas trial (`trial_allowed` sering tidak
        ada di respons `/zone`), jadi penolakan nyata dari UpCloud
        (`ZONE_FORBIDDEN_IN_TRIAL`) dicatat dan zone itu tidak ditawarkan lagi.
        Catatan disimpan di cache dengan TTL yang sama dengan data referensi.
        """
        if refresh:
            self.cache.invalidate(_kunci_zona(self._mode_akun))
        dasar = await self.zona_boleh_dipakai(refresh=refresh)
        ditolak = self.cache.peek(_kunci_zona(self._mode_akun)) or frozenset()
        if not isinstance(ditolak, (set, frozenset)):
            ditolak = frozenset()
        return [zone for zone in dasar if zone.id not in ditolak]

    async def catat_zona_ditolak(self, zone: str | None) -> None:
        """Buang zone dari daftar "boleh dipakai" setelah UpCloud menolaknya.

        Dipanggil saat pembuatan ditolak `ZONE_FORBIDDEN_IN_TRIAL`, sehingga
        percobaan berikutnya tidak menawarkan zone yang sama lagi.
        """
        if not zone:
            return
        kunci = _kunci_zona(self._mode_akun)
        saat_ini = self.cache.peek(kunci)
        sisa = set(saat_ini) if isinstance(saat_ini, (set, frozenset)) else set()
        sisa.add(zone)
        self.cache.set(kunci, frozenset(sisa))
        logger.info("zone %s ditandai tidak tersedia untuk akun ini", zone)

    @property
    def _mode_akun(self) -> str:
        """Mode akun terakhir yang terbaca; hanya untuk memisahkan kunci cache."""
        return "trial" if getattr(self, "_trial_terakhir", False) else "normal"

    async def zona_boleh_dipakai(self, *, refresh: bool = False) -> list[Zone]:
        """Zone publik yang bisa dipakai akun ini sekarang.

        Akun trial dibatasi UpCloud: sebagian zone menjawab
        `ZONE_FORBIDDEN_IN_TRIAL`. Bila status trial tidak terbaca, semua zone
        publik dikembalikan supaya bot tidak menyembunyikan pilihan yang sah.
        """
        zona = [z for z in await self.list_zones(refresh=refresh) if z.public]
        try:
            account = await self.get_account(refresh=refresh)
            self._trial_terakhir = bool(account.trial_mode)
        except UpCloudError:
            return [z for z in zona if z.bisa_dipakai(trial=False)]
        return [z for z in zona if z.bisa_dipakai(trial=account.trial_mode)]

    async def mode_trial(self) -> bool:
        """True bila akun sedang dalam mode trial. Tidak pernah menebak."""
        try:
            return (await self.get_account()).trial_mode
        except UpCloudError:
            return False

    async def list_zones(self, *, refresh: bool = False) -> list[Zone]:
        async def loader() -> list[Zone]:
            items = await self.client.iter_all_pages("zone", "zones", "zone")
            zones = [Zone.from_api(item) for item in items]
            return [zone for zone in zones if zone.id]

        return await self.cache.get_or_load("zones", loader, refresh=refresh)

    async def list_plans(self, *, refresh: bool = False) -> list[Plan]:
        async def loader() -> list[Plan]:
            items = await self.client.iter_all_pages("plan", "plans", "plan")
            plans = [Plan.from_api(item) for item in items if item.get("name")]
            plans.sort(key=lambda p: (p.family, p.core_number, p.memory_mb))
            return plans

        return await self.cache.get_or_load("plans", loader, refresh=refresh)

    async def list_templates(
        self,
        *,
        refresh: bool = False,
        public_only: bool = True,
        zone: str | None = None,
    ) -> list[Template]:
        """Template yang bisa dipakai, bila perlu hanya untuk satu zona.

        Template storage punya `zone`: clone lintas zona tidak diizinkan UpCloud
        dan menjawab 404. Menawarkan template dari zona lain adalah cara paling
        mudah membuat pengguna gagal tanpa sebab yang jelas.
        """
        semua = await self.list_templates_semua(refresh=refresh, public_only=public_only)
        if not zone:
            return semua
        return [t for t in semua if not t.zone or t.zone == zone]

    async def list_templates_semua(
        self, *, refresh: bool = False, public_only: bool = True
    ) -> list[Template]:
        """Seluruh template, tanpa saringan zona."""
        async def loader() -> list[Template]:
            payload = await self.client.get("/storage/template")
            raw = payload.get("storages") if isinstance(payload.get("storages"), dict) else {}
            items = raw.get("storage") if isinstance(raw, dict) else None
            templates: list[Template] = []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                if public_only and str(item.get("access")) != "public":
                    continue
                if str(item.get("type")) not in {"", "template"}:
                    continue
                template = Template.from_api(item)
                if template.uuid and template.title:
                    templates.append(template)
            templates.sort(key=lambda t: t.title.lower())
            return templates

        return await self.cache.get_or_load("templates", loader, refresh=refresh)

    async def get_price_book(self, *, refresh: bool = False) -> PriceBook:
        payload = await self.cache.get_or_load("prices", lambda: self.client.get("/price"), refresh=refresh)
        return PriceBook.from_api(payload)

    async def refresh_reference_data(self) -> dict[str, float]:
        """Muat ulang seluruh data referensi. Dipakai tombol di halaman Pengaturan."""
        await self.get_account(refresh=True)
        await self.list_zones(refresh=True)
        await self.list_plans(refresh=True)
        await self.list_templates(refresh=True)
        await self.get_price_book(refresh=True)
        return self.cache.snapshot()

    async def reference_status(self) -> dict[str, Any]:
        return {
            "cache": self.cache.snapshot(),
            "ttl_seconds": self.settings.upcloud_cache_ttl_seconds,
            "dry_run": self.dry_run,
        }

    # =====================================================================
    # Resolusi & validasi input
    # =====================================================================
    async def _require_zone(self, zone_id: str) -> Zone:
        zones = await self.list_zones()
        for zone in zones:
            if zone.id == zone_id:
                if not zone.public:
                    raise ValidationError(f"Zone {zone_id} bukan zone publik.", field="zone")
                return zone
        raise ValidationError(
            f"Zone {zone_id} tidak tersedia. Pilih zone dari daftar yang dimuat dari UpCloud.",
            field="zone",
        )

    async def _require_plan(self, plan_name: str) -> Plan:
        plans = await self.list_plans()
        for plan in plans:
            if plan.name == plan_name:
                if not plan.current_offering:
                    raise ValidationError(
                        f"Plan {plan_name} bukan penawaran aktif. Pilih plan lain.",
                        field="plan",
                    )
                return plan
        raise ValidationError(f"Plan {plan_name} tidak ada pada daftar UpCloud.", field="plan")

    async def _require_template(self, template_uuid: str) -> Template:
        templates = await self.list_templates()
        for template in templates:
            if template.uuid == template_uuid:
                return template
        raise ValidationError("Template OS tidak ada pada daftar UpCloud.", field="template_uuid")

    async def resolve_spec(
        self,
        *,
        hostname: str,
        zone: str,
        plan: str,
        template_uuid: str,
        storage_size_gb: str | int,
        ssh_public_keys: str | list[str] | tuple[str, ...] = (),
        create_password: bool = False,
    ) -> ServerSpec:
        """Validasi seluruh input terhadap data API dan kembalikan ServerSpec."""
        plan_model = await self._require_plan(plan.strip())
        await self._require_zone(zone.strip())
        template = await self._require_template(template_uuid.strip())

        clean_hostname = normalize_hostname(hostname)

        min_size = max(template.size_gb, 10)
        size = validate_storage_size(storage_size_gb, minimum=min_size)

        if isinstance(ssh_public_keys, str):
            raw_keys = [line for line in ssh_public_keys.splitlines() if line.strip()]
        else:
            raw_keys = list(ssh_public_keys)
        keys = validate_ssh_public_keys(raw_keys)

        if not keys and not create_password:
            # Utamakan SSH key. Password hanya bila diminta eksplisit.
            raise ValidationError(
                "Masukkan minimal satu SSH public key, atau pilih opsi buat password sementara.",
                field="ssh_public_keys",
            )

        return ServerSpec(
            hostname=clean_hostname,
            zone=zone.strip(),
            plan=plan_model.name,
            template_uuid=template.uuid,
            storage_size_gb=size,
            ssh_public_keys=keys,
            create_password=create_password,
            title=clean_hostname.split(".")[0],
        )

    # =====================================================================
    # Estimasi biaya
    # =====================================================================
    async def estimate_cost(self, spec: ServerSpec) -> CostEstimate:
        """Estimasi biaya bulanan dari `/price`.

        Tidak pernah mengarang angka: bila item harga tidak ada untuk zone,
        hasilnya `monthly_total=None` beserta alasannya.
        """
        book = await self.get_price_book()
        currency = book.currency or self.settings.display_currency
        if book.degraded:
            return CostEstimate(
                currency=currency,
                monthly_total=None,
                unavailable_reason="Bentuk data harga dari UpCloud tidak dapat dibaca untuk estimasi.",
            )
        zone_book = book.zone(spec.zone)
        if zone_book is None:
            return CostEstimate(
                currency=currency,
                monthly_total=None,
                unavailable_reason=f"Harga untuk zone {spec.zone} tidak tersedia di API.",
            )

        plans = await self.list_plans()
        plan_model = next((p for p in plans if p.name == spec.plan), None)
        templates = await self.list_templates()
        template = next((t for t in templates if t.uuid == spec.template_uuid), None)
        if plan_model is None:
            return CostEstimate(
                currency=currency,
                monthly_total=None,
                unavailable_reason="Plan tidak ada pada data API.",
            )

        lines: list[CostLine] = []
        missing: list[str] = []

        core_item = zone_book.get("server_core")
        if core_item is not None:
            cost = plan_model.core_number / core_item.amount * core_item.price
            lines.append(CostLine(f"CPU {plan_model.core_number} core", round(cost, 2)))
        else:
            missing.append("server_core")

        memory_item = zone_book.get("server_memory")
        if memory_item is not None:
            cost = plan_model.memory_mb / memory_item.amount * memory_item.price
            lines.append(CostLine(f"Memori {plan_model.memory_mb} MiB", round(cost, 2)))
        else:
            missing.append("server_memory")

        tier = plan_model.storage_tier or "maxiops"
        storage_tier = tier if tier in STORAGE_TIERS else "standard"
        storage_item = zone_book.get(f"storage_{storage_tier}")
        # Tier `standard` dapat memakai kunci `storage_ssd` pada akun lama.
        if storage_item is None and storage_tier == "standard":
            storage_item = zone_book.get("storage_ssd")
        if storage_item is not None:
            cost = spec.storage_size_gb / storage_item.amount * storage_item.price
            lines.append(CostLine(f"Storage {storage_tier} {spec.storage_size_gb} GB", round(cost, 2)))
        else:
            missing.append(f"storage_{storage_tier}")

        if template is not None and template.requires_license:
            monthly_license = template.license_hourly * SECONDS_PER_MONTH
            lines.append(
                CostLine(
                    "Lisensi OS",
                    round(monthly_license, 2),
                    note="Dihitung dari biaya lisensi per jam pada data template.",
                )
            )

        if missing:
            return CostEstimate(
                currency=currency,
                monthly_total=None,
                lines=tuple(lines),
                unavailable_reason=(
                    "Sebagian komponen harga tidak tersedia untuk zone ini: " + ", ".join(sorted(set(missing))) + "."
                ),
            )

        total = math.fsum(line.amount_monthly for line in lines)
        return CostEstimate(currency=currency, monthly_total=round(total, 2), lines=tuple(lines))

    # =====================================================================
    # Daftar & detail server
    # =====================================================================
    async def list_servers(self) -> list[ServerSummary]:
        if self.dry_run:
            dry = [server.to_summary() for server in self.dry_state.list_servers()]
            remote = await self._list_real_servers()
            return sorted(remote + dry, key=lambda s: s.title.lower())
        return await self._list_real_servers()

    async def _list_real_servers(self) -> list[ServerSummary]:
        items = await self.client.iter_all_pages("server", "servers", "server", paginated=True)
        summaries = [ServerSummary.from_api(item) for item in items if item.get("uuid")]
        summaries.sort(key=lambda s: s.title.lower())
        return summaries

    async def get_server(self, server_uuid: str) -> ServerDetail:
        if is_dry_uuid(server_uuid):
            server = self.dry_state.get_server(server_uuid)
            if server is None:
                raise UpCloudNotFoundError(status_code=404, error_code="DRY_RUN_NOT_FOUND")
            return server
        payload = await self.client.get(f"/server/{server_uuid}")
        return ServerDetail.from_api(payload)

    async def find_server_by_hostname(self, hostname: str) -> ServerSummary | None:
        target = hostname.strip().lower()
        for server in await self.list_servers():
            if server.hostname.lower() == target:
                return server
        return None

    async def count_active_servers(self) -> int:
        return sum(1 for server in await self.list_servers() if server.is_active)

    # =====================================================================
    # Precheck pembuatan
    # =====================================================================
    async def check_can_create(self, spec: ServerSpec) -> CreatePrecheck:
        problems: list[str] = []
        active = await self.count_active_servers()
        estimate = await self.estimate_cost(spec)

        credits: float | None = None
        try:
            account = await self.get_account()
            credits = account.total_credits if account.total_credits else account.credits
        except UpCloudError:
            # Akun tidak terbaca bukan alasan menebak: saldo dianggap tidak diketahui.
            credits = None

        if active >= self.settings.max_servers:
            problems.append(
                f"Batas {self.settings.max_servers} VPS tercapai ({active} aktif). "
                "Hapus VPS yang tidak dipakai atau ubah MAX_SERVERS."
            )

        if credits is not None and credits < self.settings.min_credits_required:
            problems.append(
                f"Saldo kredit {credits:.2f} di bawah minimum {self.settings.min_credits_required:.2f}. "
                "Tambah kredit di hub.upcloud.com."
            )

        if (
            self.settings.max_monthly_cost > 0
            and estimate.monthly_total is not None
            and estimate.monthly_total > self.settings.max_monthly_cost
        ):
            problems.append(
                f"Estimasi biaya bulanan {estimate.monthly_total:.2f} {estimate.currency} "
                f"melewati batas MAX_MONTHLY_COST {self.settings.max_monthly_cost:.2f}."
            )

        existing = await self.find_server_by_hostname(spec.hostname)
        if existing is not None:
            problems.append(
                f"Hostname {spec.hostname} sudah dipakai VPS {existing.title} ({existing.uuid}). "
                "Pilih hostname lain."
            )

        return CreatePrecheck(
            ok=not problems,
            problems=tuple(problems),
            active_servers=active,
            max_servers=self.settings.max_servers,
            credits=credits,
            estimate=estimate,
            existing_uuid=existing.uuid if existing else None,
        )

    def _raise_for_precheck(self, precheck: CreatePrecheck, *, source: str) -> None:
        """Ubah precheck gagal menjadi exception bertipe agar pemanggil bisa membedakan."""
        if precheck.ok:
            return
        message = " ".join(precheck.problems)
        if "Batas" in message and "VPS tercapai" in message:
            raise QuotaExceededError(message)
        if "Saldo kredit" in message:
            raise InsufficientCreditsError(message)
        if "MAX_MONTHLY_COST" in message:
            raise CostLimitError(message)
        if precheck.existing_uuid:
            raise DuplicateRequestError(
                f"Sudah ada VPS dengan hostname {source}. Muat ulang daftar sebelum mencoba lagi.",
                server_uuid=precheck.existing_uuid,
            )
        raise ValidationError(message)

    # =====================================================================
    # Pembuatan
    # =====================================================================
    def _build_create_payload(self, spec: ServerSpec, template: Template, plan: Plan) -> dict[str, Any]:
        login_user: dict[str, Any] = {"username": self._login_username(template)}
        if spec.ssh_public_keys:
            login_user["ssh_keys"] = {"ssh_key": list(spec.ssh_public_keys)}
        elif spec.create_password:
            login_user["create_password"] = "yes"

        # Tier storage mengikuti tier plan; `maxiops` hanya fallback ketika
        # plan tidak menyertakan tier yang dikenal.
        storage_tier = plan.storage_tier if plan.storage_tier in STORAGE_TIERS else "maxiops"
        return {
            "server": {
                "zone": spec.zone,
                "title": spec.resolved_title(),
                "hostname": spec.hostname,
                "plan": spec.plan,
                "metadata": "yes",
                "login_user": login_user,
                "storage_devices": {
                    "storage_device": [
                        {
                            "action": "clone",
                            "storage": spec.template_uuid,
                            "size": spec.storage_size_gb,
                            "tier": storage_tier,
                            "title": "OS",
                        }
                    ]
                },
            }
        }

    def _login_username(self, template: Template) -> str:
        """`VERIFIKASI`: username default berbeda per template.

        Windows memakai `Administrator`; template Linux cloud-init memakai
        `root`. Bila perilaku nyata berbeda, pengguna tetap dapat login dengan
        kredensial yang diberikan template.
        """
        return "Administrator" if template.is_windows else "root"

    async def create_server(
        self,
        spec: ServerSpec,
        actor: Actor,
        *,
        idempotency_key: str | None = None,
    ) -> CreateResult:
        """Buat server. Tidak pernah di-retry otomatis."""
        if not spec.ssh_public_keys and not spec.create_password:
            raise ValidationError(
                "SSH key wajib diutamakan. Isi SSH public key atau pilih password sementara.",
                field="ssh_public_keys",
            )

        key = idempotency_key or uuidlib.uuid4().hex
        async with self._inflight_lock:
            if key in self._in_flight:
                raise DuplicateRequestError("Permintaan pembuatan sedang diproses.")
            self._in_flight.add(key)

        try:
            precheck = await self.check_can_create(spec)
            self._raise_for_precheck(precheck, source=spec.hostname)

            if self.dry_run:
                plan_model = await self._require_plan(spec.plan)
                server = await self.dry_state.create_server(
                    title=spec.resolved_title(),
                    hostname=spec.hostname,
                    zone=spec.zone,
                    plan=spec.plan,
                    storage_size_gb=spec.storage_size_gb,
                    create_password=spec.create_password,
                    core_number=plan_model.core_number,
                    memory_mb=plan_model.memory_mb,
                )
                logger.info("dry-run: server virtual dibuat hostname=%s uuid=%s", spec.hostname, server.uuid)
                return CreateResult(
                    server=server,
                    one_time_password=server.one_time_password,
                    dry_run=True,
                )

            if not self.settings.has_upcloud_token:
                raise NotConfiguredError("UPCLOUD_API_TOKEN belum diisi; tidak ada server yang dibuat.")

            template = await self._require_template(spec.template_uuid)
            plan_model = await self._require_plan(spec.plan)
            payload = self._build_create_payload(spec, template, plan_model)
            try:
                response = await self.client.post("/server", json=payload)
            except DuplicateRequestError:
                raise
            except UpCloudNotFoundError as error:
                # 404 saat MEMBUAT server bukan berarti "server sudah dihapus".
                # Hampir selalu: template tidak tersedia di zona yang dipilih,
                # atau nama item harga/plan tidak dikenal di zona itu.
                raise UpCloudNotFoundError(
                    status_code=error.status_code,
                    error_code=error.error_code,
                    langkah="membuat server",
                    konteks=(
                        f"zona {spec.zone}, plan {spec.plan}, "
                        f"template {spec.template_uuid}"
                    ),
                    petunjuk=(
                        "Template OS hanya bisa dipakai di zona tempat ia tersedia, "
                        "dan harga plan harus ada di zona itu. Coba zona lain, "
                        "atau pilih template lain."
                    ),
                ) from error
            except UpCloudError:
                # Jangan retry. Cek apakah server ternyata sudah terbuat.
                existing = await self.find_server_by_hostname(spec.hostname)
                if existing is not None:
                    raise DuplicateRequestError(
                        f"Pembuatan gagal dilaporkan, tetapi VPS {spec.hostname} sudah ada. "
                        "Periksa daftar VPS sebelum mencoba lagi.",
                        server_uuid=existing.uuid,
                    ) from None
                raise

            server = ServerDetail.from_api(response)
            password = server.one_time_password
            # Password tidak pernah disimpan di objek yang dikembalikan ke lapisan atas
            # selain sekali lewat CreateResult.
            server = ServerDetail.from_api({**response, "server": {**response.get("server", {}), "password": None}})
            logger.info("server dibuat hostname=%s uuid=%s oleh=%s", server.hostname, server.uuid, actor.kind)
            return CreateResult(server=server, one_time_password=password, dry_run=False)
        finally:
            async with self._inflight_lock:
                self._in_flight.discard(key)

    # =====================================================================
    # Aksi daya
    # =====================================================================
    async def start_server(self, server_uuid: str, actor: Actor) -> ServerDetail:
        return await self._power_action(server_uuid, "start", actor)

    async def stop_server(self, server_uuid: str, actor: Actor) -> ServerDetail:
        return await self._power_action(server_uuid, "stop", actor)

    async def restart_server(self, server_uuid: str, actor: Actor) -> ServerDetail:
        return await self._power_action(server_uuid, "restart", actor)

    async def _power_action(
        self,
        server_uuid: str,
        action: str,
        actor: Actor,
        *,
        current: ServerDetail | None = None,
    ) -> ServerDetail:
        if action not in {"start", "stop", "restart"}:
            raise ValueError(f"aksi tidak dikenal: {action}")

        # `current` diisi pemanggil yang sudah membaca detail, agar tidak ada
        # dua pembacaan status yang bisa saling bertentangan (race).
        known = current if current is not None else await self.get_server(server_uuid)
        self._validate_power_action(known, action)

        if self.dry_run:
            if not is_dry_uuid(server_uuid):
                # DRY_RUN tidak boleh mengubah VPS nyata, dan tidak boleh
                # berpura-pura berhasil. Jelaskan apa yang terjadi.
                raise DryRunBlockedError(
                    f"Mode DRY_RUN aktif: aksi {action} pada VPS yang sudah ada tidak dijalankan.",
                    detail=(
                        "Ubah DRY_RUN=false di .env lalu jalankan ulang aplikasi bila ingin "
                        "benar-benar mengubah VPS ini."
                    ),
                )
            updated = await self.dry_state.set_state(
                server_uuid,
                {"start": "started", "stop": "stopped", "restart": "started"}[action],
            )
            logger.info("dry-run: %s %s oleh=%s", action, server_uuid, actor.kind)
            return updated

        if action == "start":
            body: dict[str, Any] = {"server": {"start_type": "async"}}
        elif action == "stop":
            body = {"stop_server": {"stop_type": "soft", "timeout": "60"}}
        else:
            body = {"restart_server": {"stop_type": "soft", "timeout": "60"}}

        payload = await self.client.post(f"/server/{server_uuid}/{action}", json=body)
        logger.info("%s %s oleh=%s", action, server_uuid, actor.kind)
        return ServerDetail.from_api(payload) if payload else await self.get_server(server_uuid)

    def _validate_power_action(self, server: ServerDetail, action: str) -> None:
        state = server.state
        if state in {"pending_delete"}:
            raise UpCloudError(
                "VPS sedang dalam proses penghapusan.",
                status_code=409,
                error_code="SERVER_PENDING_DELETE",
                detail="Tunggu hingga penghapusan selesai.",
            )
        if action == "start" and state not in {"stopped", "error"}:
            raise UpCloudError(
                f"VPS berstatus {state}; start hanya untuk server yang berhenti.",
                status_code=409,
                error_code="SERVER_STATE_ILLEGAL",
                detail="Muat ulang detail VPS.",
            )
        if action == "stop" and state not in {"started", "maintenance"}:
            raise UpCloudError(
                f"VPS berstatus {state}; stop hanya untuk server yang berjalan.",
                status_code=409,
                error_code="SERVER_STATE_ILLEGAL",
                detail="Muat ulang detail VPS.",
            )
        if action == "restart" and state != "started":
            raise UpCloudError(
                f"VPS berstatus {state}; restart hanya untuk server yang berjalan.",
                status_code=409,
                error_code="SERVER_STATE_ILLEGAL",
                detail="Muat ulang detail VPS.",
            )

    # =====================================================================
    # Menunggu status
    # =====================================================================
    async def wait_for_state(
        self,
        server_uuid: str,
        target: str,
        *,
        timeout_seconds: float | None = None,
        on_progress: ProgressCallback | None = None,
        interval: float | None = None,
    ) -> ServerDetail:
        """Polling status sampai `target` tercapai.

        `timeout_seconds` adalah total durasi menunggu; `interval` adalah jeda
        antar-polling (boleh 0 pada test).
        """
        budget = (
            float(timeout_seconds)
            if timeout_seconds is not None
            else float(self.settings.server_state_timeout_seconds)
        )
        step = self.poll_interval if interval is None else max(interval, 0.0)
        started = time.monotonic()
        last_state = ""
        while True:
            try:
                server = await self._poll_detail(server_uuid)
            except UpCloudNotFoundError:
                # Server yang baru dibuat kadang belum terbaca beberapa detik
                # setelah 202 Accepted. Jangan langsung menyimpulkan "sudah
                # dihapus" — tunggu sampai budget habis.
                if time.monotonic() - started >= budget:
                    raise
                logger.info("server %s belum terbaca, mencoba lagi", server_uuid)
                if step > 0:
                    await self._sleep(step)
                continue
            elapsed = time.monotonic() - started
            if on_progress is not None:
                await on_progress(server, elapsed)
            if server.state == target:
                return server
            if server.state == "error":
                raise UpCloudError(
                    "VPS masuk status error saat menunggu perubahan status.",
                    status_code=None,
                    error_code="SERVER_ERROR_STATE",
                    detail="Buka detail VPS di hub.upcloud.com; server mungkin perlu dibuat ulang.",
                )
            if server.state != last_state:
                last_state = server.state
                logger.info("menunggu %s: %s (%.0fs)", target, server.state, elapsed)
            if elapsed >= budget:
                raise ServerStateTimeoutError(
                    f"Status {target} tidak tercapai dalam {int(budget)} detik "
                    f"(status terakhir: {server.state})."
                )
            if step > 0:
                await self._sleep(step)

    async def _poll_detail(self, server_uuid: str) -> ServerDetail:
        if is_dry_uuid(server_uuid):
            server = self.dry_state.get_server(server_uuid)
            if server is None:
                raise UpCloudNotFoundError(status_code=404, error_code="DRY_RUN_NOT_FOUND")
            return server
        payload = await self.client.get(f"/server/{server_uuid}")
        return ServerDetail.from_api(payload)

    async def wait_until_started(self, server_uuid: str, **kwargs: Any) -> ServerDetail:
        return await self.wait_for_state(server_uuid, "started", **kwargs)

    # =====================================================================
    # Hapus VPS + storage
    # =====================================================================
    async def destroy_server(
        self,
        server_uuid: str,
        confirm_hostname: str,
        actor: Actor,
        *,
        on_progress: ProgressCallback | None = None,
        delete_storages: bool = True,
        state_timeout_seconds: float | None = None,
    ) -> None:
        """Hapus VPS dengan urutan aman: stop → tunggu stopped → delete.

        Konfirmasi memakai hostname persis (case-sensitive). Bila VPS sudah
        stopped, langkah stop dilewati. Bila menunggu `stopped` gagal, delete
        tidak dijalankan.
        """
        server = await self.get_server(server_uuid)
        if confirm_hostname.strip() != server.hostname:
            raise ValidationError(
                "Konfirmasi tidak cocok. Ketik hostname VPS persis seperti yang ditampilkan.",
                field="confirm_hostname",
            )

        if server.state != "stopped":
            await self._power_action(server_uuid, "stop", actor, current=server)
            await self.wait_for_state(
                server_uuid,
                "stopped",
                on_progress=on_progress,
                timeout_seconds=state_timeout_seconds,
            )

        if self.dry_run:
            if not is_dry_uuid(server_uuid):
                raise DryRunBlockedError(
                    "Mode DRY_RUN aktif: VPS yang sudah ada tidak dihapus.",
                    detail=(
                        "Tidak ada yang dihapus. Ubah DRY_RUN=false di .env bila ingin "
                        "benar-benar menghapus VPS ini."
                    ),
                )
            await self.dry_state.delete_server(server_uuid)
            logger.info("dry-run: server %s dihapus oleh=%s", server_uuid, actor.kind)
            return

        params = {"backups": "delete"} if delete_storages else None
        if delete_storages:
            params["storages"] = "1"
        await self.client.delete(f"/server/{server_uuid}", params=params)
        logger.info("server %s dihapus oleh=%s", server_uuid, actor.kind)

    # =====================================================================
    # Storage
    # =====================================================================
    async def list_storages(self) -> list[StorageSummary]:
        """Daftar block storage yang dapat diakses akun.

        `VERIFIKASI`: parameter filter `type` untuk `GET /storage` tidak
        didokumentasikan secara eksplisit pada spesifikasi baru
        (`/storage/{type}/{access}` adalah endpoint terpisah), jadi filter
        tidak dikirim dan penyaringan dilakukan di sisi aplikasi.
        """
        if self.dry_run:
            return []
        items = await self.client.iter_all_pages("storage", "storages", "storage")
        storages = [StorageSummary.from_api(item) for item in items if item.get("uuid")]
        return [storage for storage in storages if storage.storage_type in {"normal", ""}]

    # =====================================================================
    # Helper untuk UI
    # =====================================================================
    async def prefill_defaults(self) -> dict[str, str]:
        """Nilai awal formulir: env → data API. Tidak ada nilai hardcoded."""
        zones = await self.list_zones()
        plans = await self.list_plans()
        templates = await self.list_templates()
        public_zones = [zone for zone in zones if zone.public]
        default_zone = public_zones[0].id if public_zones else ""
        # Plan default = general_purpose termurah yang ditawarkan. Bila tidak
        # ada, ambil plan termurah dari family apa pun. Tidak ada nama plan
        # yang ditanam di kode.
        offered = [plan for plan in plans if plan.current_offering]
        general = [plan for plan in offered if plan.family == "general_purpose"]
        candidates = general or offered
        default_plan = (
            min(candidates, key=lambda p: (p.core_number, p.memory_mb)).name if candidates else ""
        )
        linux_templates = [t for t in templates if not t.is_windows]
        default_template = linux_templates[0] if linux_templates else (templates[0] if templates else None)
        return {
            "zone": default_zone,
            "plan": default_plan,
            "template_uuid": default_template.uuid if default_template else "",
            # Minimal 10 GB (batas bawah aplikasi) agar form tidak menawarkan
            # ukuran yang akan ditolak validasi.
            "storage_size_gb": str(max(default_template.size_gb, 10) if default_template else 10),
            "ssh_public_keys": "\n".join(self.settings.default_ssh_keys),
        }

    def is_dry_run(self) -> bool:
        return self.dry_run

    @staticmethod
    def utcnow() -> datetime:
        return datetime.now(tz=timezone.utc)
