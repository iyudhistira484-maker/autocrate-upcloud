"""Metrik Prometheus untuk `/metrics`.

Kenapa ada: `/healthz` menjawab "proses ini hidup", tetapi tidak bisa menjawab
pertanyaan yang muncul jam 3 pagi — "sejak kapan bot mati?", "berapa request
gagal hari ini?", "berapa lama pembuatan VPS terakhir?". Metrik mengisi celah
itu tanpa menambah database: semuanya disimpan di memori proses.

Dua aturan yang dijaga di sini:

1. **Tidak ada data pribadi.** Label hanya berisi method, path **berpola**
   (UUID/angka diganti `:id`), status, dan nama aksi. Tidak ada hostname VPS,
   nama akun, atau IP.
2. **Tidak ada nominal uang.** Metrik menghitung *jumlah* server dan *durasi*,
   tidak pernah saldo/kredit — sejalan dengan keputusan produk.

`/metrics` hanya didaftarkan bila `METRICS_ENABLED=true` (default) **dan**
`METRICS_TOKEN` terisi. Tanpa token, endpoint tidak ada sama sekali (404),
bukan "ada tapi kosong": metrik operasional tetap membocorkan pola pemakaian.
"""

from __future__ import annotations

import re
import time
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# UUID (dengan/tanpa tanda hubung) dan angka panjang apa pun di path diganti
# `:id` supaya kardinalitas label tetap rendah dan tidak membocorkan identitas.
_UUID = re.compile(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")
_ANGKA = re.compile(r"(?<=/)\d+(?=/|$)")

# Path yang tidak perlu dihitung: terlalu ramai dan tidak memberi informasi.
_DIABAIKAN = ("/static/", "/metrics", "/favicon")


def normalisasi_path(path: str) -> str:
    """Ubah path konkret menjadi pola agar label metrik tidak meledak."""
    bersih = _UUID.sub(":id", path)
    bersih = _ANGKA.sub(":id", bersih)
    return bersih or "/"


class Metrik:
    """Kumpulan metrik dengan registry sendiri (tidak mengotori default)."""

    def __init__(self, *, namespace: str = "autocrate") -> None:
        self.registry = CollectorRegistry(auto_describe=True)

        self.permintaan = Counter(
            f"{namespace}_http_requests_total",
            "Jumlah request HTTP menurut metode, path berpola, dan status.",
            ("method", "path", "status"),
            registry=self.registry,
        )
        self.durasi = Histogram(
            f"{namespace}_http_request_duration_seconds",
            "Durasi request HTTP.",
            ("method", "path"),
            buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
            registry=self.registry,
        )
        self.aksi_total = Counter(
            f"{namespace}_actions_total",
            "Aksi domain (buat/start/stop/hapus) menurut hasil.",
            ("action", "outcome"),
            registry=self.registry,
        )
        self.durasi_aksi = Histogram(
            f"{namespace}_action_duration_seconds",
            "Durasi aksi domain yang memanggil UpCloud.",
            ("action",),
            buckets=(0.5, 1, 2, 5, 10, 30, 60, 120, 300),
            registry=self.registry,
        )
        self.server_dikelola = Gauge(
            f"{namespace}_servers_managed",
            "Jumlah VPS yang tercatat dibuat lewat aplikasi (per akun).",
            ("account",),
            registry=self.registry,
        )
        self.info = Gauge(
            f"{namespace}_build_info",
            "Selalu 1; label berisi versi dan mode, untuk alerting versi.",
            ("version", "dry_run", "multi_account"),
            registry=self.registry,
        )

    # --- pembantu ---------------------------------------------------------
    def catat_request(self, method: str, path: str, status: int, detik: float) -> None:
        if any(path.startswith(prefix) for prefix in _DIABAIKAN):
            return
        pola = normalisasi_path(path)
        self.permintaan.labels(method=method, path=pola, status=str(status)).inc()
        self.durasi.labels(method=method, path=pola).observe(detik)

    def catat_aksi(self, action: str, outcome: str, detik: float | None = None) -> None:
        self.aksi_total.labels(action=action, outcome=outcome).inc()
        if detik is not None:
            self.durasi_aksi.labels(action=action).observe(detik)

    def set_info(self, *, version: str, dry_run: bool, multi_account: bool) -> None:
        self.info.clear()  # buang nilai versi lama agar tidak ada dua seri
        self.info.labels(
            version=version,
            dry_run="1" if dry_run else "0",
            multi_account="1" if multi_account else "0",
        ).set(1)

    def set_server_dikelola(self, per_akun: dict[str, int]) -> None:
        self.server_dikelola.clear()
        for akun, jumlah in per_akun.items():
            self.server_dikelola.labels(account=akun).set(jumlah)

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST


class Pengukur:
    """Context manager untuk mengukur durasi aksi dan mencatat hasilnya."""

    def __init__(self, metrik: Metrik | None, action: str) -> None:
        self._metrik = metrik
        self._action = action
        self._mulai = 0.0

    def __enter__(self) -> "Pengukur":
        self._mulai = time.perf_counter()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if self._metrik is not None:
            detik = time.perf_counter() - self._mulai
            self._metrik.catat_aksi(
                self._action, "gagal" if exc_type is not None else "sukses", detik
            )
        return False  # jangan telan exception


# ---------------------------------------------------------------------------
# Singleton proses.
#
# Lapisan DB (penulisan log aktivitas) perlu mencatat metrik tanpa tahu soal
# FastAPI, dan tanpa membuat registry terpisah yang tidak terbaca `/metrics`.
# Karena itu ada satu instance global di sini; `create_app()` memakai instance
# yang sama.
# ---------------------------------------------------------------------------
_GLOBAL: Metrik | None = None


def global_metrics() -> Metrik:
    global _GLOBAL
    if _GLOBAL is None:
        _GLOBAL = Metrik()
    return _GLOBAL


def reset_global_metrics() -> None:
    """Untuk tes: mulai dari registry bersih."""
    global _GLOBAL
    _GLOBAL = None
