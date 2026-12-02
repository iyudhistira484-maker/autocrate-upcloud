"""Test perintah dasar bot lewat Dispatcher nyata (tanpa jaringan)."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "command,expected",
    [
        ("/start", "PiuVps"),
        ("/help", "Bantuan"),
        ("/list", "Daftar VPS"),
        ("/balance", "Saldo"),
        ("/presets", "Preset"),
        ("/create", "Pilih zone"),
    ],
)
async def test_perintah_menghasilkan_balasan(harness, command: str, expected: str) -> None:
    await harness.send(command)
    assert expected in harness.last_text()


async def test_start_menampilkan_tombol_utama(harness) -> None:
    await harness.send("/start")
    rows = harness.last_markup_rows()
    assert rows
    labels = [text for row in rows for text, _ in row]
    assert "Buat VPS" in labels
    assert all(len(row) <= 2 for row in rows), "maksimal 2 tombol per baris"


async def test_user_asing_ditolak_semua_perintah(harness) -> None:
    for command in ("/start", "/create", "/list", "/balance", "/presets", "/help"):
        harness.reset_output()
        await harness.send(command, user_id=999)
        assert "Akses ditolak" in harness.last_text()


async def test_callback_user_asing_ditolak(harness) -> None:
    # `act:create` kini punya handler; yang menolak adalah middleware akses,
    # jadi tidak ada pesan menu yang terkirim — hanya alert penolakan.
    await harness.click("act:create", user_id=999)
    assert harness.texts() == ["Akses ditolak. Akun Telegram ini tidak terdaftar sebagai pengguna panel."]
    from aiogram.fsm.storage.base import StorageKey

    key = StorageKey(bot_id=42, chat_id=111, user_id=111)
    assert await harness.storage.get_state(key) is None


async def test_cancel_membersihkan_state(harness) -> None:
    await harness.send("/create")
    await harness.click("act:zone:fi-hel1")
    await harness.click("act:cancel")
    assert "Dibatalkan" in harness.last_text()

    await harness.send("/list")
    assert "Daftar VPS" in harness.last_text()
    keys = await harness.storage.get_state(key=_key())
    assert keys is None


async def test_help_tidak_memuat_emoji_dekoratif(harness) -> None:
    await harness.send("/help")
    text = harness.last_text()
    assert not any(char in text for char in "🚀✨🔥👍😀🎉")
    assert "<b>" in text


def _key():
    from aiogram.fsm.storage.base import StorageKey

    return StorageKey(bot_id=harness_bot_id(), chat_id=111, user_id=111)


def harness_bot_id() -> int:
    return 42
