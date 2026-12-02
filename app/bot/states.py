"""State FSM bot.

Alur pembuatan: zone → plan → os → storage → hostname → ssh → ringkasan →
konfirmasi. Alur hapus: pilih server → ketik hostname → proses.

Data state hanya berisi pilihan yang belum tentu valid (mis. `zone`) dan
`idempotency_key`. Tidak pernah memuat password atau token.
"""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class CreateFlow(StatesGroup):
    zone = State()
    plan = State()
    plan_cari = State()
    os = State()
    storage = State()
    hostname = State()
    ssh = State()
    summary = State()
    confirm = State()


class DeleteFlow(StatesGroup):
    prompt = State()


class PresetFlow(StatesGroup):
    pick = State()
    hostname = State()
    ssh = State()
