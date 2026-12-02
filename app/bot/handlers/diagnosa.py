"""`/diagnosa` — periksa data UpCloud yang dipakai wizard.

Dibuat untuk kasus "pembuatan VPS selalu gagal 404": tanpa alat ini, satu-
satunya cara menebak adalah membaca log server. Perintah ini memanggil API
yang sama dengan wizard lalu melaporkan apa yang **kosong** atau **bentrok**,
mis. zone yang tidak punya harga, template yang sudah ditarik, atau hostname
yang sudah dipakai.
"""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.bot import texts
from app.core.errors import AppError
from app.upcloud.service import UpCloudService

router = Router(name="diagnosa")


@router.message(Command("diagnosa", "diagnose"))
async def cmd_diagnosa(message: Message, service: UpCloudService) -> None:
    baris = ["<b>Diagnosa UpCloud</b>", ""]
    try:
        zona = [z for z in await service.list_zones() if z.public]
        paket = [p for p in await service.list_plans() if p.current_offering]
        templat = await service.list_templates()
        buku = await service.get_price_book()
    except AppError as error:
        await message.answer(texts.error_message(error.message, error.detail))
        return

    baris.append(f"Zone publik   : <code>{len(zona)}</code>")
    baris.append(f"Plan aktif    : <code>{len(paket)}</code>")
    baris.append(f"Template OS   : <code>{len(templat)}</code>")
    baris.append(f"Data harga    : {'terbaca' if not buku.degraded else 'TIDAK terbaca'}")
    baris.append("")

    # Zone tanpa harga: pembuatan di zone itu akan ditolak walau wizard lolos.
    tanpa_harga = [z.id for z in zona if buku.zone(z.id) is None]
    if tanpa_harga:
        baris.append("<b>Zone tanpa data harga</b>")
        baris.append(", ".join(f"<code>{z}</code>" for z in tanpa_harga))
        baris.append("Jangan pilih zone ini sampai data harga terbaca.")
        baris.append("")
    else:
        baris.append("Semua zone publik punya data harga. ✅")
        baris.append("")

    # Template per zone: template publik biasanya tanpa zone, tapi template
    # privat (punya zone) hanya bisa di-clone di zone asalnya.
    per_zona: dict[str, int] = {}
    for template in templat:
        kunci = template.zone or "semua zone"
        per_zona[kunci] = per_zona.get(kunci, 0) + 1
    if per_zona:
        baris.append("<b>Template per zone</b>")
        for kunci, jumlah in sorted(per_zona.items()):
            baris.append(f"{kunci}: <code>{jumlah}</code>")

    if not templat:
        baris.append("")
        baris.append(
            "Tidak ada template publik. Pembuatan VPS tidak mungkin berhasil "
            "sampai UpCloud mengembalikan daftar template."
        )

    await message.answer("\n".join(baris), disable_web_page_preview=True)
