"""Aset gambar bot (banner anime) di satu tempat.

Banner dikirim sebagai *foto* pada `/start` dan `/help`. Bila berkasnya tidak
ada — misalnya image dibangun tanpa folder `assets/` — bot tetap bekerja:
`kirim_banner()` mengembalikan False dan pemanggil jatuh ke teks biasa.
"""

from __future__ import annotations

import logging
import pathlib

from aiogram.types import FSInputFile

logger = logging.getLogger(__name__)

ASSETS_DIR = pathlib.Path(__file__).resolve().parent / "assets"

# Nama berkas → dipakai handler. Sengaja hanya dua: banner pembuka dan bantuan.
WELCOME_BANNER = "welcome.jpg"
HELP_BANNER = "help.jpg"


def banner(nama: str) -> FSInputFile | None:
    """Berkas banner siap kirim, atau None bila tidak tersedia."""
    path = ASSETS_DIR / nama
    if not path.is_file():
        logger.warning("banner bot tidak ditemukan: %s", path)
        return None
    return FSInputFile(path)


def tersedia() -> bool:
    """True bila semua banner ada — dipakai test dan `check-config`."""
    return all((ASSETS_DIR / n).is_file() for n in (WELCOME_BANNER, HELP_BANNER))
