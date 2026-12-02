"""Inline keyboard bot.

Aturan desain (docs/ARCHITECTURE.md §6):
- Maksimal 2 tombol per baris.
- Selalu ada navigasi Kembali dan Batal pada alur bertahap.
- Teks tombol memakai kata kerja yang jelas; data teknis dipersingkat.
- Callback data pendek dan stabil (dibatasi 64 byte oleh Telegram).
"""

from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.core.formatting import format_currency, format_memory, status_label
from app.upcloud.models import Plan, ServerSummary, Template, Zone

CB = "act"


def _pair(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    """Bangun keyboard: maksimal 2 tombol per baris, sesuai urutan `rows`."""
    builder = InlineKeyboardBuilder()
    widths: list[int] = []
    for row in rows:
        if not row:
            continue
        for text, data in row:
            builder.button(text=text, callback_data=data)
        widths.append(len(row))
    builder.adjust(*widths)
    return builder.as_markup()


def main_menu(*, dry_run: bool, multi_account: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [("Buat VPS", f"{CB}:create"), ("Daftar VPS", f"{CB}:list")],
        [("Saldo", f"{CB}:balance"), ("Preset", f"{CB}:presets")],
    ]
    baris_akhir = [("Bantuan", f"{CB}:help")]
    if multi_account:
        baris_akhir.append(("Akun", "act:accounts"))
    rows.append(baris_akhir)
    return _pair(rows)


def account_picker(choices: list, current_id: int | None) -> InlineKeyboardMarkup:
    """Satu tombol per akun aktif; akun yang sedang dipakai ditandai ✓."""
    rows: list[list[tuple[str, str]]] = []
    for item in choices:
        if not item.is_active:
            continue
        label = f"{'✓ ' if item.id == current_id else ''}{item.label}"
        rows.append([(label[:32], f"act:acc:{item.id}")])
    rows.append([("Menu", f"{CB}:home")])
    return _pair(rows)


def zones(zones: list[Zone], *, page: int = 0, per_page: int = 6) -> InlineKeyboardMarkup:
    start = page * per_page
    chunk = zones[start : start + per_page]
    rows: list[list[tuple[str, str]]] = []
    for index in range(0, len(chunk), 2):
        pair = chunk[index : index + 2]
        rows.append([(zone.description[:28], f"{CB}:zone:{zone.id}") for zone in pair])
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("Sebelumnya", f"{CB}:zonepage:{page - 1}"))
    if start + per_page < len(zones):
        nav.append(("Berikutnya", f"{CB}:zonepage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("Kembali", f"{CB}:home"), ("Batal", f"{CB}:cancel")])
    return _pair(rows)


def plans(plans: list[Plan], *, page: int = 0, per_page: int = 6) -> InlineKeyboardMarkup:
    start = page * per_page
    chunk = plans[start : start + per_page]
    rows: list[list[tuple[str, str]]] = []
    for index in range(0, len(chunk), 2):
        pair = chunk[index : index + 2]
        rows.append([(plan_label(plan), f"{CB}:plan:{plan.name}") for plan in pair])
    rows.append([("Cari plan…", f"{CB}:plansearch:0")])
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("Sebelumnya", f"{CB}:planpage:{page - 1}"))
    if start + per_page < len(plans):
        nav.append(("Berikutnya", f"{CB}:planpage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("Kembali", f"{CB}:back:zone"), ("Batal", f"{CB}:cancel")])
    return _pair(rows)


def templates(templates: list[Template], *, page: int = 0, per_page: int = 6) -> InlineKeyboardMarkup:
    start = page * per_page
    chunk = templates[start : start + per_page]
    rows: list[list[tuple[str, str]]] = []
    for index in range(0, len(chunk), 2):
        pair = chunk[index : index + 2]
        rows.append(
            [
                (
                    template.title[:24] + (" …" if len(template.title) > 24 else ""),
                    f"{CB}:os:{template.uuid}",
                )
                for template in pair
            ]
        )
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("Sebelumnya", f"{CB}:ospage:{page - 1}"))
    if start + per_page < len(templates):
        nav.append(("Berikutnya", f"{CB}:ospage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("Kembali", f"{CB}:back:plan"), ("Batal", f"{CB}:cancel")])
    return _pair(rows)


def storage() -> InlineKeyboardMarkup:
    """Ukuran storage memakai ukuran template: tombol Lanjut + navigasi."""
    return _pair(
        [
            [("Pakai ukuran template", f"{CB}:storage:next")],
            [("Kembali", f"{CB}:back:os"), ("Batal", f"{CB}:cancel")],
        ]
    )


def ssh(*, has_default_key: bool) -> InlineKeyboardMarkup:
    rows: list[list[tuple[str, str]]] = []
    if has_default_key:
        rows.append([("Pakai key default", f"{CB}:ssh:default")])
    rows.append([("Buat password sementara", f"{CB}:ssh:password")])
    rows.append([("Kembali", f"{CB}:back:hostname"), ("Batal", f"{CB}:cancel")])
    return _pair(rows)


def summary() -> InlineKeyboardMarkup:
    rows = [
        [("Konfirmasi dan buat", f"{CB}:create:confirm")],
        [("Kembali", f"{CB}:back:ssh"), ("Batal", f"{CB}:cancel")],
    ]
    return _pair(rows)


def servers(servers: list[ServerSummary], *, page: int = 0, per_page: int = 6) -> InlineKeyboardMarkup:
    rows: list[list[tuple[str, str]]] = []
    start = page * per_page
    chunk = servers[start : start + per_page]
    for index in range(0, len(chunk), 2):
        pair = chunk[index : index + 2]
        rows.append(
            [
                (
                    f"{server.title[:16]} · {status_label(server.state)}",
                    f"{CB}:server:{server.uuid}",
                )
                for server in pair
            ]
        )
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("Sebelumnya", f"{CB}:listpage:{page - 1}"))
    if start + per_page < len(servers):
        nav.append(("Berikutnya", f"{CB}:listpage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("Muat ulang", f"{CB}:list"), ("Kembali", f"{CB}:home")])
    return _pair(rows)


def server_actions(server: ServerSummary) -> InlineKeyboardMarkup:
    rows: list[list[tuple[str, str]]] = []
    if server.state in {"stopped", "error"}:
        rows.append([("Start", f"{CB}:start:{server.uuid}")])
    if server.state == "started":
        rows.append([("Stop", f"{CB}:stop:{server.uuid}"), ("Restart", f"{CB}:restart:{server.uuid}")])
    if server.state in {"started", "stopped", "error"}:
        rows.append([("Hapus", f"{CB}:delete:{server.uuid}")])
    rows.append([("Detail", f"{CB}:server:{server.uuid}"), ("Daftar", f"{CB}:list")])
    return _pair(rows)


def delete_confirm(server: ServerSummary) -> InlineKeyboardMarkup:
    rows = [
        [("Lanjut hapus", f"{CB}:deleteconfirm:{server.uuid}")],
        [("Kembali", f"{CB}:server:{server.uuid}"), ("Batal", f"{CB}:cancel")],
    ]
    return _pair(rows)


def presets(items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows: list[list[tuple[str, str]]] = []
    for index in range(0, len(items), 2):
        rows.append([(name[:24], f"{CB}:preset:{preset_id}") for preset_id, name in items[index : index + 2]])
    rows.append([("Kembali", f"{CB}:home")])
    return _pair(rows)


def back_cancel(*, back: str) -> InlineKeyboardMarkup:
    return _pair([[("Kembali", f"{CB}:back:{back}"), ("Batal", f"{CB}:cancel")]])


def after_login() -> InlineKeyboardMarkup:
    return _pair([[("Detail VPS", f"{CB}:list"), ("Menu", f"{CB}:home")]])


def plan_label(plan: Plan, estimate: str | None = None) -> str:
    """Label tombol plan.

    Nama plan dipakai **apa adanya**: UpCloud punya ~190 plan aktif dan
    singkatan seperti "1x 1GB" membuat pengguna menebak. Memori ditambahkan
    hanya bila berbeda dari nama plan.
    """
    text = plan.name
    memori = format_memory(plan.memory_mb)
    if memori and memori.lower() not in plan.name.lower():
        text += f" · {memori}"
    if estimate:
        text += f" · {estimate}"
    return text


def currency_label(amount: float | None, currency: str) -> str:
    return format_currency(amount, currency)
