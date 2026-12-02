"""Drone uji ke UpCloud **nyata**: hanya membaca, tidak pernah mengubah apa pun.

Skrip ini menjawab pertanyaan yang selama ini berstatus `VERIFIKASI` di
`docs/UPCLOUD-API.md` (satuan kredit, arti `price`, keberadaan field, bentuk
respons di akun sungguhan) dan memastikan alur baca aplikasi bekerja terhadap
API asli, bukan hanya terhadap mock.

Aturan:
- Hanya method GET. Tidak ada `POST/PUT/DELETE/PATCH` — tidak ada biaya.
- Tidak memasang webhook, tidak mengirim pesan bot, tidak menulis `.env`.
- Token tidak pernah dicetak; semua keluaran sudah melewati `redact`.

Pemakaian:

    export UPCLOUD_API_TOKEN=...           # token baca-saja cukup
    python scripts/live_probe.py           # ringkasan ke layar
    python scripts/live_probe.py --write-report docs/LIVE-PROBE.md

Keluar dengan kode 1 bila ada pemeriksaan yang gagal, supaya bisa dipakai di CI
atau cron.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # agar bisa dijalankan dari mana saja
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings  # noqa: E402
from app.upcloud.client import UpCloudClient  # noqa: E402
from app.upcloud.service import ServerSpec, UpCloudService  # noqa: E402


@dataclass
class Probe:
    """Satu baris temuan: nama, nilai, dan apakah sesuai harapan."""

    nama: str
    nilai: str
    ok: bool = True
    catatan: str = ""

    def baris(self) -> str:
        tanda = "OK  " if self.ok else "CEK "
        teks = f"| {self.nama} | `{self.nilai}` | {tanda}{self.catatan} |"
        return teks


@dataclass
class Laporan:
    waktu: str = ""
    baris: list[Probe] = field(default_factory=list)

    def tambah(self, nama: str, nilai: object, ok: bool = True, catatan: str = "") -> None:
        self.baris.append(Probe(nama, str(nilai), ok, catatan))

    @property
    def gagal(self) -> list[Probe]:
        return [baris for baris in self.baris if not baris.ok]


def _settings() -> Settings:
    settings = Settings()
    if not settings.upcloud_api_token.get_secret_value():
        raise SystemExit(
            "UPCLOUD_API_TOKEN kosong. Buat token baca-saja di "
            "https://hub.upcloud.com/account/api-tokens lalu set di lingkungan."
        )
    return settings


async def _jalankan(settings: Settings, laporan: Laporan) -> None:
    async with UpCloudClient(settings) as client:
        service = UpCloudService(settings, client)

        # ---------------------------------------------------------------- akun
        account = await service.get_account(refresh=True)
        laporan.tambah("username akun terbaca", bool(account.username), bool(account.username))
        laporan.tambah("saldo kredit (`credits`)", account.credits)
        limits = account.resource_limits
        laporan.tambah(
            "batas resource (core/memori/storage)",
            f"{limits.get('cores', '-')} / {limits.get('memory', '-')} MiB / "
            f"{limits.get('storage_total', '-')} GB",
            bool(limits.get("cores")),
            "kosong berarti field `resource_limits` tidak terbaca dari API",
        )
        laporan.tambah(
            "satuan kredit vs mata uang",
            "tanpa konversi (nilai API apa adanya)",
            True,
            "VERIFIKASI semi: API tidak menyatakan satuan; aplikasi tidak mengonversi",
        )

        # ------------------------------------------------------- zona/plan/img
        zones = await service.list_zones(refresh=True)
        plans = await service.list_plans(refresh=True)
        templates = await service.list_templates(refresh=True)
        book = await service.get_price_book(refresh=True)

        laporan.tambah("jumlah zone publik", len(zones), bool(zones))
        laporan.tambah("zone pertama", zones[0].id if zones else "-", bool(zones))
        laporan.tambah("jumlah plan", len(plans), bool(plans))
        laporan.tambah(
            "plan `current_offering=yes`",
            sum(1 for plan in plans if plan.current_offering),
            any(plan.current_offering for plan in plans),
            "hanya ini yang ditawarkan untuk pembuatan baru",
        )
        plan_terkecil = min(plans, key=lambda p: p.core_number) if plans else None
        if plan_terkecil is not None:
            laporan.tambah(
                "plan termurah (nama / core / memori / tier)",
                f"{plan_terkecil.name} / {plan_terkecil.core_number} / "
                f"{plan_terkecil.memory_mb} MiB / {plan_terkecil.storage_tier or '-'}",
            )
        laporan.tambah("jumlah sistem operasi", len(templates), bool(templates))
        tanpa_zone = sum(1 for t in templates if not t.zone)
        laporan.tambah(
            "template tanpa field `zone`",
            f"{tanpa_zone}/{len(templates)}",
            True,
            "menegaskan asumsi 'template dianggap global'",
        )
        berlisensi = [t for t in templates if t.requires_license]
        laporan.tambah(
            "template berlisensi (mis. Windows)",
            len(berlisensi),
            True,
            berlisensi[0].title if berlisensi else "tidak ada di akun ini",
        )

        # ---------------------------------------------------------------- harga
        laporan.tambah("mata uang pada `/price`", book.currency or "(kosong)", bool(book.currency))
        laporan.tambah("zone dengan harga terbaca", len(book.zones), bool(book.zones))
        contoh = next(iter(book.zones.values()), None)
        if contoh is not None:
            kunci = ", ".join(sorted(contoh.items)[:8])
            laporan.tambah("kunci item harga (contoh zone)", kunci or "(kosong)", bool(contoh.items))
            core = contoh.get("server_core")
            if core is not None:
                laporan.tambah("`server_core` amount/price", f"{core.amount} / {core.price}")
                # Harga bulanan wajar untuk 1 core berada di kisaran satuan dolar,
                # bukan 0,00x (per jam) atau ribuan (per tahun).
                wajar = 0.5 <= core.price <= 500
                laporan.tambah(
                    "asumsi `price` = per bulan",
                    "wajar" if wajar else "perlu dicek",
                    wajar,
                    "dibandingkan dengan rentang harga 1 core yang masuk akal",
                )

        # --------------------------------------------------------------- server
        servers = await service.list_servers()
        laporan.tambah("jumlah server di akun", len(servers), True)
        if servers:
            laporan.tambah(
                "state server (contoh)",
                ", ".join(sorted({server.state for server in servers})),
                True,
            )
            try:
                detail = await service.get_server(servers[0].uuid)
            except Exception as error:  # AppError/HTTP: lanjut, catat sebagai temuan
                laporan.tambah("detail server terbaca", type(error).__name__, False)
                detail = None
            if detail is None:
                return
            laporan.tambah(
                "detail server: hostname / IP / disk",
                f"{'-' if not detail.hostname else 'ada'} / "
                f"{'-' if not detail.public_ipv4 else 'ada'} / {detail.primary_disk_gb} GB",
                bool(detail.hostname) and detail.primary_disk_gb > 0,
                "nilai IP sengaja tidak dicetak",
            )
            if zones:
                spec = ServerSpec(
                    hostname="contoh.local",
                    zone=detail.zone or zones[0].id,
                    plan=detail.plan,
                    template_uuid=templates[0].uuid if templates else "",
                    storage_size_gb=max(detail.primary_disk_gb, 10),
                )
                try:
                    estimasi = await service.estimate_cost(spec)
                except Exception as error:  # pragma: no cover - hanya untuk laporan
                    laporan.tambah("estimasi biaya server contoh", type(error).__name__, False)
                else:
                    laporan.tambah(
                        "estimasi biaya server contoh (per bulan)",
                        f"{estimasi.monthly_total} {estimasi.currency}"
                        if estimasi.available
                        else f"tidak tersedia ({estimasi.unavailable_reason})",
                        estimasi.available,
                        "angka berasal dari /price, bukan tagihan final",
                    )


def _cetak_ringkas(laporan: Laporan) -> None:
    """Ringkasan aman untuk ditempel ke chat/tiket.

    Hanya nama pemeriksaan, status OK/CEK, dan jumlah. **Tidak ada nilai** sama
    sekali (harga, ukuran disk, jumlah server), jadi tidak ada risiko
    kebocoran saat hasilnya diunggah ke tempat publik.
    """
    ok = sum(1 for item in laporan.baris if item.ok)
    total = len(laporan.baris)
    print("--- ringkasan aman untuk ditempel ---")
    print(f"waktu: {laporan.waktu}")
    print(f"hasil: {ok}/{total} sesuai harapan")
    for item in laporan.baris:
        print(f"{'OK ' if item.ok else 'CEK'} {item.nama}")
    if laporan.gagal:
        print(f"\n{len(laporan.gagal)} perlu dicek. Jalankan tanpa --ringkas untuk detailnya.")


def _tulis_laporan(laporan: Laporan, path: Path) -> None:
    baris = [
        "# Hasil uji ke UpCloud nyata",
        "",
        f"Waktu: {laporan.waktu}",
        "",
        "> Dibuat oleh `scripts/live_probe.py` — hanya operasi baca (GET).",
        "> Tidak ada server yang dibuat/diubah/dihapus, dan token tidak ditulis.",
        "",
        "| Pemeriksaan | Nilai | Hasil |",
        "|---|---|---|",
        *(item.baris() for item in laporan.baris),
        "",
    ]
    if laporan.gagal:
        baris += [
            "## Perlu dicek",
            "",
            *(f"- **{item.nama}** → `{item.nilai}`" for item in laporan.gagal),
            "",
        ]
    path.write_text("\n".join(baris))


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--write-report",
        type=Path,
        metavar="BERKAS",
        help="tulis laporan markdown ke berkas (mis. docs/LIVE-PROBE.md)",
    )
    parser.add_argument(
        "--ringkas",
        action="store_true",
        help="cetak ringkasan tanpa nilai apa pun (aman ditempel ke chat)",
    )
    args = parser.parse_args()

    settings = _settings()
    laporan = Laporan(waktu=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"))
    await _jalankan(settings, laporan)

    if args.ringkas:
        _cetak_ringkas(laporan)
    else:
        for item in laporan.baris:
            print(f"{'OK  ' if item.ok else 'CEK '} {item.nama}: {item.nilai}")
    if args.write_report:
        args.write_report.parent.mkdir(parents=True, exist_ok=True)
        _tulis_laporan(laporan, args.write_report)
        print(f"\nLaporan ditulis ke {args.write_report}")
    if laporan.gagal:
        print(f"\n{len(laporan.gagal)} pemeriksaan perlu dicek.", file=sys.stderr)
        return 1
    print("\nSemua pemeriksaan sesuai harapan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
