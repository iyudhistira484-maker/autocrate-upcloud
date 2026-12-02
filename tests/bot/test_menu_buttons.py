"""Setiap tombol pada menu bot harus punya penerima.

Regresi nyata: tombol "Buat VPS" (`act:create`) pernah dipancarkan tanpa satu
pun handler yang menanganinya. Akibatnya tombol ditekan dan tidak terjadi apa
pun — Telegram hanya menampilkan ikon jam lalu menghilang, tanpa galat di log.
Hanya perintah `/create` yang berfungsi.

Tes ini menekan setiap tombol menu lewat Dispatcher sungguhan, jadi tombol yang
kehilangan penerima akan gagal di sini, bukan di tangan pengguna.
"""

from __future__ import annotations

import pytest

from app.bot import keyboards


@pytest.mark.parametrize(
    ("nama", "callback"),
    [
        ("Buat VPS", "act:create"),
        ("Daftar VPS", "act:list"),
        ("Saldo", "act:balance"),
        ("Preset", "act:presets"),
        ("Akun", "act:accounts"),
        ("Bantuan", "act:help"),
        ("Menu", "act:home"),
    ],
)
async def test_tombol_menu_menghasilkan_respons(harness, nama: str, callback: str) -> None:
    await harness.send("/start")
    sebelum = len(harness.session.calls)
    await harness.click(callback)
    sesudah = harness.session.calls[sebelum:]

    # Handler wajib menjawab callback (menutup ikon jam) dan mengirim/mengubah pesan.
    menjawab = [c for c in sesudah if "answerCallbackQuery" in type(c).__name__ or "answer" in str(c).lower()]
    pesan = [c for c in sesudah if "SendMessage" in type(c).__name__ or "EditMessageText" in type(c).__name__]
    assert menjawab or pesan, f"Tombol {nama!r} ({callback}) tidak menghasilkan apa pun"
    assert pesan, f"Tombol {nama!r} ({callback}) tidak mengirim pesan"


async def test_tombol_buat_vps_membuka_langkah_zone(harness) -> None:
    """Tombol "Buat VPS" harus masuk ke wizard yang sama dengan /create."""
    await harness.send("/start")
    await harness.click("act:create")

    from aiogram.fsm.storage.base import StorageKey

    key = StorageKey(bot_id=42, chat_id=111, user_id=111)
    assert await harness.storage.get_state(key) == "CreateFlow:zone"
    assert "fi-hel1" in " ".join(harness.callback_data()), "zone tidak ditawarkan"


async def test_semua_tombol_pada_menu_utama_dikenali(harness) -> None:
    """Tombol yang dipancarkan menu utama harus sama dengan daftar yang diuji."""
    markup = keyboards.main_menu(dry_run=False, multi_account=True)
    data = [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert data == [
        "act:create",
        "act:list",
        "act:balance",
        "act:presets",
        "act:help",
        "act:accounts",
    ]


async def test_start_mengirim_banner_anime(harness) -> None:
    """/start mengirim foto banner, bukan hanya teks."""
    from app.bot import assets

    assert assets.tersedia(), "banner bot hilang dari app/bot/assets/"
    await harness.send("/start")
    assert harness.session.photos(), "tidak ada SendPhoto"
    assert harness.session.photos()[-1].endswith("welcome.jpg")


async def test_help_mengirim_banner(harness) -> None:
    await harness.send("/help")
    assert harness.session.photos()[-1].endswith("help.jpg")
    assert "Bantuan" in harness.last_text()


async def test_tanpa_banner_bot_tetap_menjawab(harness, monkeypatch) -> None:
    """Image tanpa folder assets/ tidak boleh membuat /start gagal."""
    from app.bot import assets

    monkeypatch.setattr(assets, "banner", lambda _nama: None)
    await harness.send("/start")
    assert harness.session.photos() == []
    assert "PiuVps" in harness.last_text()


async def test_perintah_salah_ketik_dijawab(harness) -> None:
    """`/lst` dulu tidak menghasilkan apa pun — terlihat seperti bot mati."""
    await harness.send("/lst")
    assert "tidak dikenal" in harness.last_text()
    assert harness.last_markup_rows(), "tanpa menu, pengguna tidak tahu jalan keluar"
