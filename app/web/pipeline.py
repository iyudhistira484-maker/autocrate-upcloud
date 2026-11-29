"""Operasi panjang dashboard: pembuatan dan penghapusan VPS dengan progres nyata.

Kenapa pipeline terpisah dari route:

- `POST /servers` tidak boleh menahan request sampai 5 menit (menunggu
  `started`). Route membuat job, lalu halaman progres mem-poll status job.
- Tahap yang ditampilkan adalah tahap **sebenarnya** dari service layer
  (precheck → POST → menunggu `started` → selesai), bukan animasi.
- Kunci idempotensi ditulis ke DB sebelum request dikirim, jadi klik ganda
  maupun dua tab tidak bisa membuat dua server.

`WebFlowStore` menyimpan status di memori proses (data kecil, tanpa password).
Password sementara hanya disimpan bila `create_password` dipilih, ditampilkan
sekali di halaman hasil, dan langsung dihapus dari store.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid as uuidlib
from dataclasses import dataclass, field
from app.core.config import Settings
from app.core.errors import AppError, DuplicateRequestError
from app.db import repository as repo
from app.db.session import Database
from app.upcloud.models import ServerDetail
from app.upcloud.service import Actor, ServerSpec, UpCloudService

logger = logging.getLogger(__name__)

STEP_QUEUED = "menunggu"
STEP_RUNNING = "berjalan"
STEP_DONE = "selesai"
STEP_FAILED = "gagal"
STEP_SKIPPED = "dilewati"

JOB_PENDING = "pending"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"
JOB_CANCELLED = "cancelled"

TERMINAL_JOB_STATES = frozenset({JOB_DONE, JOB_FAILED, JOB_CANCELLED})


@dataclass
class Step:
    label: str
    state: str = STEP_QUEUED
    detail: str = ""
    started_at: float | None = None
    finished_at: float | None = None

    def start(self, detail: str = "") -> None:
        self.state = STEP_RUNNING
        self.started_at = time.monotonic()
        if detail:
            self.detail = detail

    def finish(self, detail: str = "", *, state: str = STEP_DONE) -> None:
        self.state = state
        self.finished_at = time.monotonic()
        if detail:
            self.detail = detail

    @property
    def elapsed(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return max(end - self.started_at, 0.0)


@dataclass
class ServerJob:
    """Satu operasi pembuatan VPS."""

    key: str
    actor: Actor
    spec: ServerSpec
    zone_label: str = ""
    os_title: str = ""
    monthly_total: float | None = None
    currency: str = "USD"
    dry_run: bool = True
    state: str = JOB_PENDING
    steps: list[Step] = field(default_factory=list)
    message: str = ""
    detail: str = ""
    server: ServerDetail | None = None
    one_time_password: str | None = None
    # Akun pemilik job: log harus tercatat di akun yang benar.
    account_id: int = 1
    error_code: str = ""
    created_at: float = field(default_factory=time.monotonic)
    cancel_requested: bool = False

    def step(self, label: str) -> Step | None:
        return next((item for item in self.steps if item.label == label), None)

    @property
    def is_finished(self) -> bool:
        return self.state in TERMINAL_JOB_STATES

    @property
    def uuid(self) -> str:
        return self.server.uuid if self.server else ""


@dataclass
class _Slot:
    key: str
    label: str
    message: str = ""
    cancelled: bool = False
    created_at: float = field(default_factory=time.monotonic)


class WebFlowStore:
    """Penyimpanan job di memori proses, dengan batas jumlah entri."""

    def __init__(self, *, max_jobs: int = 40, clock=time.monotonic) -> None:
        self.max_jobs = max_jobs
        self._clock = clock
        self._jobs: dict[str, ServerJob] = {}
        self._slots: dict[str, _Slot] = {}

    # --- job ---------------------------------------------------------------
    def add(self, job: ServerJob) -> None:
        self._jobs[job.key] = job
        if len(self._jobs) > self.max_jobs:
            finished = sorted(
                (item for item in self._jobs.values() if item.is_finished),
                key=lambda item: item.created_at,
            )
            for stale in finished[: len(self._jobs) - self.max_jobs]:
                self._jobs.pop(stale.key, None)

    def get(self, key: str) -> ServerJob | None:
        return self._jobs.get(key)

    def owned_by(self, key: str, actor: Actor, account_id: int | None = None) -> ServerJob | None:
        """Job milik aktor ini — dan, bila diberikan, milik akun ini.

        Akun ikut diperiksa: dengan multi-akun, aktor yang sama (admin) bekerja
        untuk beberapa akun, sehingga tanpa pemeriksaan akun job milik akun lain
        bisa dibuka dan hostname-nya bocor.
        """
        job = self._jobs.get(key)
        if job is None or job.actor != actor:
            return None
        if account_id is not None and job.account_id != int(account_id):
            return None
        return job

    def take_password(self, key: str, actor: Actor, account_id: int | None = None) -> str | None:
        """Ambil password sekali pakai; setelah dibaca, dihapus dari memori."""
        job = self.owned_by(key, actor, account_id)
        if job is None:
            return None
        password, job.one_time_password = job.one_time_password, None
        return password

    def drop(self, key: str) -> None:
        self._jobs.pop(key, None)

    # --- slot penghapusan --------------------------------------------------
    def open_slot(self, key: str, label: str) -> None:
        self._slots[key] = _Slot(key=key, label=label)

    def slot(self, key: str) -> _Slot | None:
        return self._slots.get(key)

    def request_cancel(self, key: str) -> None:
        slot = self._slots.get(key)
        if slot is not None:
            slot.cancelled = True

    def close_slot(self, key: str, message: str = "") -> None:
        slot = self._slots.get(key)
        if slot is not None:
            self._slots[key] = _Slot(key=key, label=slot.label, message=message, created_at=slot.created_at)

    def drop_slot(self, key: str) -> None:
        self._slots.pop(key, None)

    def clear(self) -> None:
        self._jobs.clear()
        self._slots.clear()


# ---------------------------------------------------------------------------
# Pembuatan
# ---------------------------------------------------------------------------
CREATE_STEPS = (
    "Memeriksa kuota dan saldo",
    "Mengirim permintaan ke UpCloud",
    "Menunggu status started",
    "Mencatat log aktivitas",
)
STATE_HINTS = {
    "maintenance": "menyiapkan disk dan jaringan",
    "started": "server berjalan",
    "stopped": "server berhenti",
    "error": "server masuk status error",
}


async def run_create_job(
    job: ServerJob,
    *,
    service: UpCloudService,
    db: Database,
    settings: Settings,
) -> None:
    """Jalankan pembuatan VPS dan perbarui tahap job. Tidak pernah melempar."""
    job.state = JOB_RUNNING
    step_precheck, step_request, step_wait, step_log = job.steps

    def log(status: str, message: str) -> None:
        try:
            with db.begin() as session:
                repo.add_log(
                    session,
                    actor_kind=job.actor.kind,
                    actor_id=job.actor.id,
                    action="create_server",
                    status=status,
                    target_type="server",
                    target_id=job.uuid,
                    target_label=job.spec.hostname,
                    message=message,
                    dry_run=service.is_dry_run(),
                    account_id=job.account_id,
                )
        except Exception:  # pragma: no cover - DB sementara tidak tersedia
            logger.exception("gagal menulis log aktivitas")

    def finish_key(state: str) -> None:
        try:
            with db.begin() as session:
                repo.finish_idempotent_action(
                    session, job.key, state=state, server_uuid=job.uuid, account_id=job.account_id
                )
        except Exception:  # pragma: no cover
            logger.exception("gagal menutup kunci idempotensi")

    try:
        step_precheck.start()
        precheck = await service.check_can_create(job.spec)
        if not precheck.ok:
            step_precheck.finish(precheck.problems[0] if precheck.problems else "Ditolak.", state=STEP_FAILED)
            job.state = JOB_FAILED
            job.error_code = "PRECHECK_FAILED"
            job.message = precheck.problems[0] if precheck.problems else "Pemeriksaan awal gagal."
            job.detail = (
                "Perbaiki penyebab di atas lalu coba lagi. Tidak ada server yang dibuat."
            )
            for step in (step_request, step_wait, step_log):
                step.finish("tidak dijalankan", state=STEP_SKIPPED)
            finish_key("failed")
            log("failed", job.message)
            return
        step_precheck.finish(
            f"{precheck.active_servers}/{precheck.max_servers} VPS terpakai, "
            f"saldo {precheck.credits:.2f}" if precheck.credits is not None else "Kuota dan saldo aman"
        )

        step_request.start()
        result = await service.create_server(job.spec, job.actor, idempotency_key=job.key)
        job.server = result.server
        job.one_time_password = result.one_time_password
        step_request.finish(f"UUID {result.server.uuid}")

        step_wait.start("menunggu status started")
        last_state = {"state": ""}

        async def on_progress(server: ServerDetail, elapsed: float) -> None:
            job.server = server
            hint = STATE_HINTS.get(server.state, server.state or "menunggu")
            if hint != last_state["state"]:
                last_state["state"] = hint
                step_wait.detail = f"{hint} ({int(elapsed)}s)"

        started = await service.wait_until_started(
            result.server.uuid,
            on_progress=on_progress,
            timeout_seconds=float(settings.server_state_timeout_seconds),
        )
        job.server = started
        step_wait.finish(f"status {started.state}")

        step_log.start()
        log("ok", f"{started.uuid} -> {started.state}")
        step_log.finish("log tersimpan")
        finish_key("done")
        job.state = JOB_DONE
        job.message = "VPS siap dipakai."
        job.detail = ""
    except DuplicateRequestError as error:
        _fail(job, step_request, error.message, error.detail or "", code="DUPLICATE_REQUEST")
        finish_key("done")
        log("failed", error.message)
    except AppError as error:
        _fail(job, _current_step(job), error.message, error.detail or "", code=error.code)
        finish_key("failed")
        log("failed", error.message)
    except Exception as error:  # pragma: no cover - jaring pengaman
        logger.exception("pembuatan VPS gagal tak terduga")
        _fail(
            job,
            _current_step(job),
            "Pembuatan VPS berhenti karena kesalahan tak terduga.",
            "Periksa daftar VPS sebelum mencoba lagi agar tidak membuat server ganda.",
            code="UNEXPECTED",
        )
        finish_key("failed")
        log("failed", "kesalahan tak terduga")
        logger.debug("detail error: %s", type(error).__name__)


def _current_step(job: ServerJob) -> Step:
    for step in job.steps:
        if step.state == STEP_RUNNING:
            return step
    return job.steps[0]


def _fail(job: ServerJob, step: Step, message: str, detail: str, *, code: str) -> None:
    if step.state != STEP_FAILED:
        step.finish(message, state=STEP_FAILED)
    for pending in job.steps:
        if pending.state == STEP_QUEUED:
            pending.finish("tidak dijalankan", state=STEP_SKIPPED)
    job.state = JOB_FAILED
    job.message = message
    job.detail = detail
    job.error_code = code


def build_create_job(
    *,
    actor: Actor,
    spec: ServerSpec,
    estimate_total: float | None,
    currency: str,
    zone_label: str,
    os_title: str,
    dry_run: bool,
    key: str | None = None,
    account_id: int = 1,
) -> ServerJob:
    return ServerJob(
        key=key or uuidlib.uuid4().hex,
        account_id=account_id,
        actor=actor,
        spec=spec,
        zone_label=zone_label,
        os_title=os_title,
        monthly_total=estimate_total,
        currency=currency,
        dry_run=dry_run,
        steps=[Step(label) for label in CREATE_STEPS],
    )


# ---------------------------------------------------------------------------
# Penghapusan
# ---------------------------------------------------------------------------
async def run_destroy(
    slot_key: str,
    *,
    server_uuid: str,
    hostname: str,
    confirm_hostname: str,
    actor: Actor,
    service: UpCloudService,
    db: Database,
    store: WebFlowStore,
    account_id: int = 1,
) -> str:
    """Hapus VPS (stop → tunggu stopped → delete). Mengembalikan pesan hasil/error."""
    try:
        await service.destroy_server(
            server_uuid,
            confirm_hostname,
            actor,
            on_progress=_destroy_progress(store, slot_key),
        )
    except AppError as error:
        _log_destroy(
            db, actor, server_uuid, hostname, "failed", error.message, service, account_id
        )
        store.close_slot(slot_key, message=error.message)
        return error.message
    except Exception:  # pragma: no cover
        logger.exception("penghapusan VPS gagal tak terduga")
        message = "Penghapusan berhenti karena kesalahan tak terduga."
        _log_destroy(db, actor, server_uuid, hostname, "failed", message, service, account_id)
        store.close_slot(slot_key, message=message)
        return message

    try:
        with db.begin() as session:
            repo.mark_server_destroyed(session, server_uuid)
    except Exception:  # pragma: no cover
        logger.exception("gagal menandai server terhapus di registry")

    _log_destroy(
        db, actor, server_uuid, hostname, "ok", f"{server_uuid} dihapus", service, account_id
    )
    store.close_slot(slot_key, message="")
    if service.is_dry_run():
        return "Mode DRY_RUN: tidak ada server nyata yang dihapus."
    return "VPS dan storage-nya sudah dihapus."


def _destroy_progress(store: WebFlowStore, slot_key: str):
    async def on_progress(server: ServerDetail, elapsed: float) -> None:
        slot = store.slot(slot_key)
        if slot is None:
            return
        if slot.cancelled:
            # Pembatalan hanya diizinkan selama fase stop; setelah DELETE tidak
            # ada cara membatalkan, jadi kita berhenti menandai progres saja.
            slot.message = "Pembatalan diminta setelah proses tidak bisa dibatalkan."
            return
        hint = STATE_HINTS.get(server.state, server.state or "menunggu")
        slot.message = f"menunggu {server.state} ({int(elapsed)}s) — {hint}"

    return on_progress


def _log_destroy(
    db: Database,
    actor: Actor,
    server_uuid: str,
    hostname: str,
    status: str,
    message: str,
    service: UpCloudService,
    account_id: int = 1,
) -> None:
    try:
        with db.begin() as session:
            repo.add_log(
                session,
                account_id=account_id,
                actor_kind=actor.kind,
                actor_id=actor.id,
                action="destroy_server",
                status=status,
                target_type="server",
                target_id=server_uuid,
                target_label=hostname,
                message=message,
                dry_run=service.is_dry_run(),
            )
    except Exception:  # pragma: no cover
        logger.exception("gagal menulis log penghapusan")


async def run_job_safely(coro) -> None:  # pragma: no cover - dipakai asyncio.create_task
    """Bungkus task agar exception tidak hilang diam-diam."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("job latar belakang gagal")

