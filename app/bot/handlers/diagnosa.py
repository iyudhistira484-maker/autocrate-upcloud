"""`/diagnosa` — periksa data UpCloud yang dipakai wizard & daftar VPS.

Dibuat untuk kasus "pembuatan VPS selalu gagal 404". Tanpa alat ini, satu-
satunya cara menebak adalah membaca log server. Perintah ini memanggil
**setiap** endpoint satu per satu, sehingga jalur mana yang 404 bisa langsung
ditunjuk — termasuk saat galatnya datang dari gateway, bukan dari API.
"""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from html import escape

from app.core.errors import AppError, UpCloudError
from app.upcloud.service import UpCloudService

router = Router(name="diagnosa")

# (label, jalur, kunci koleksi, kunci item, berhalaman?)
_ENDPOINT = (
    ("Akun", "/account", None, None, False),
    ("Zone", "/zone", "zones", "zone", False),
    ("Plan", "/plan", "plans", "plan", False),
    ("Template OS", "/storage/template", "storages", "storage", False),
    ("Harga", "/price", None, None, False),
    ("Daftar VPS", "/server", "servers", "server", True),
)


@router.message(Command("diagnosa", "diagnose"))
async def cmd_diagnosa(message: Message, service: UpCloudService) -> None:
    baris = [
        "<b>Diagnosa UpCloud</b>",
        f"Endpoint dasar: <code>{escape(service.settings.upcloud_api_base_url)}</code>",
        f"Token API    : {'terbaca' if service.settings.has_upcloud_token else 'KOSONG'}",
        "",
    ]

    gagal: list[str] = []
    for label, jalur, koleksi, item, berhalaman in _ENDPOINT:
        try:
            if koleksi is None:
                await service.client.get(jalur)
                baris.append(f"{label}: <b>OK</b>")
            else:
                data = await service.client.iter_all_pages(
                    jalur, koleksi, item, paginated=berhalaman
                )
                baris.append(f"{label}: <b>OK</b> ({len(data)})")
                # Daftar VPS kosong itu normal; daftar referensi yang kosong tidak.
                if not data and jalur != "/server":
                    gagal.append(
                        f"{label} kosong: API menjawab tanpa isi. Wizard tidak bisa "
                        "menawarkan pilihan untuk bagian ini."
                    )
        except UpCloudError as error:
            keterangan = error.error_code or "-"
            if error.message:
                keterangan = f"{keterangan} · {error.message}"
            baris.append(f"{label}: <b>GAGAL</b> — {escape(keterangan)}")
            if error.path:
                baris.append(f"  {escape(error.path)}")
            if error.upstream:
                baris.append(f"  Jawaban: {escape(error.upstream)}")
            gagal.append(label)
        except AppError as error:
            baris.append(f"{label}: <b>GAGAL</b> — {escape(error.message)}")
            gagal.append(label)

    if gagal:
        baris += [
            "",
            "<b>Artinya</b>",
            "Bot tidak bisa membaca data UpCloud di atas. Semua perintah "
            "(termasuk /list dan /create) akan gagal selama ini terjadi.",
            "",
            "<b>Yang perlu diperiksa</b>",
            "• <code>UPCLOUD_API_TOKEN</code> di <code>.env</code> masih valid "
            "dan punya izin baca.",
            "• <code>UPCLOUD_API_BASE_URL</code> = <code>https://api.upcloud.com/1.3</code>",
            "(awalan <code>/1.3</code> wajib ada; tanpa itu semua jalur jadi 404).",
            "• Container bisa keluar ke internet: "
            "<code>docker compose exec autocrate curl -sI https://api.upcloud.com/1.3/account</code>",
        ]
    else:
        baris += ["", "Semua data terbaca. ✅"]
        try:
            akun = await service.get_account()
            baris.append(
                f"Mode trial   : {'YA' if akun.trial_mode else 'tidak'}"
            )
        except AppError:
            pass
        try:
            buku = await service.get_price_book()
            zona = [z for z in await service.list_zones() if z.public]
            tanpa_harga = [z.id for z in zona if buku.zone(z.id) is None]
            if tanpa_harga:
                baris += [
                    "",
                    "<b>Zone tanpa data harga</b>",
                    ", ".join(f"<code>{z}</code>" for z in tanpa_harga),
                    "Jangan pilih zone ini sampai data harga terbaca.",
                ]
            boleh = await service.zona_terverifikasi()
            if boleh:
                baris += [
                    "",
                    "<b>Zone yang bisa dipakai</b>",
                    ", ".join(f"<code>{zone.id}</code>" for zone in boleh),
                ]
            if len(boleh) < len(zona):
                baris += [
                    "",
                    f"{len(zona) - len(boleh)} zone disembunyikan: sudah ditolak "
                    "UpCloud untuk akun ini, atau ditandai tidak tersedia saat trial.",
                    "Kirim <code>/ujizona ya</code> untuk membuktikan zone mana "
                    "yang benar-benar boleh — tanpa membuat VPS.",
                ]
            templat = await service.list_templates()
            per_zona: dict[str, int] = {}
            for template in templat:
                kunci = template.zone or "semua zone"
                per_zona[kunci] = per_zona.get(kunci, 0) + 1
            if per_zona:
                baris += ["", "<b>Template per zone</b>"]
                baris += [f"{k}: <code>{n}</code>" for k, n in sorted(per_zona.items())]
        except AppError:
            pass

    await message.answer("\n".join(baris), disable_web_page_preview=True)


@router.message(Command("ujizona"))
async def cmd_uji_zona(message: Message, service: UpCloudService) -> None:
    """`/ujizona ya` — buktikan zone mana yang boleh dipakai akun ini.

    Dilakukan dengan mengirim permintaan pembuatan yang **pasti gagal** sesudah
    pemeriksaan zone: storage-nya sengaja memakai UUID yang tidak ada. Jadi
    tidak ada VPS yang terbuat, tetapi UpCloud tetap menjawab apakah zone itu
    diizinkan (403 `ZONE_FORBIDDEN_IN_TRIAL`) atau tidak (404 `STORAGE_NOT_FOUND`).
    """
    if "ya" not in (message.text or "").lower():
        await message.answer(
            "Perintah ini mengirim satu permintaan uji ke UpCloud **per zone** "
            "(tanpa membuat VPS) untuk membuktikan zone mana yang diizinkan "
            "akun trial Anda.\n\nKetik <code>/ujizona ya</code> untuk menjalankan.",
            disable_web_page_preview=True,
        )
        return

    try:
        zona = [z for z in await service.list_zones() if z.public]
        plans = [p for p in await service.list_plans() if p.current_offering]
    except AppError as error:
        await message.answer(f"Gagal memuat data: {escape(error.message)}")
        return
    if not zona or not plans:
        await message.answer("Zone atau plan tidak tersedia; tidak ada yang bisa diuji.")
        return

    umum = [p for p in plans if p.family == "general_purpose"] or plans
    plan = min(umum, key=lambda p: (p.core_number, p.memory_mb))
    await message.answer(
        f"Menguji <code>{len(zona)}</code> zone dengan plan "
        f"<code>{escape(plan.name)}</code>…"
    )

    boleh: list[str] = []
    ditolak: list[str] = []
    tidak_pasti: list[str] = []
    for zone in zona:
        try:
            await service.client.post(
                "/server",
                json={
                    "server": {
                        "zone": zone.id,
                        "title": "uji-zone",
                        "hostname": "uji-zone",
                        "plan": plan.name,
                        "storage_devices": {
                            "storage_device": [
                                {
                                    "action": "clone",
                                    # UUID yang tidak ada: uji tidak boleh
                                    # benar-benar membuat VPS.
                                    "storage": "00000000-0000-4000-8000-000000000000",
                                    "size": 10,
                                    "tier": "maxiops",
                                }
                            ]
                        },
                    }
                },
            )
        except UpCloudError as error:
            kode = error.error_code or ""
            if kode in {"ZONE_FORBIDDEN_IN_TRIAL", "ZONE_FORBIDDEN", "ZONE_FORBIDDEN_IN_TRIAL_MODE"}:
                ditolak.append(zone.id)
            elif kode.startswith("STORAGE"):
                # Zone lolos pemeriksaan izin; yang gagal hanya storage uji.
                boleh.append(zone.id)
            else:
                tidak_pasti.append(f"{zone.id} ({kode or error.message})")
        except AppError as error:
            tidak_pasti.append(f"{zone.id} ({error.message})")

    baris = ["<b>Hasil uji zone</b>", ""]
    if boleh:
        baris += ["<b>Boleh dipakai</b>", ", ".join(f"<code>{z}</code>" for z in boleh), ""]
    if ditolak:
        baris += ["<b>Ditolak untuk akun ini</b>", ", ".join(f"<code>{z}</code>" for z in ditolak), ""]
        for z in ditolak:
            await service.catat_zona_ditolak(z)
    if tidak_pasti:
        baris += ["<b>Tidak bisa disimpulkan</b>", ", ".join(escape(t) for t in tidak_pasti), ""]
    baris.append("Tidak ada VPS yang dibuat oleh uji ini.")
    await message.answer("\n".join(baris), disable_web_page_preview=True)
