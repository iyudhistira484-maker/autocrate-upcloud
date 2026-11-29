"""Format tampilan: mata uang, tanggal, ukuran, dan status.

Satu sumber untuk web dan bot supaya format konsisten. Bahasa Indonesia,
angka rata kanan di UI ditangani CSS (`font-variant-numeric: tabular-nums`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STATUS_LABELS: dict[str, str] = {
    "started": "Berjalan",
    "stopped": "Berhenti",
    "maintenance": "Dalam proses",
    "error": "Error",
    "pending_delete": "Akan dihapus",
}

STATUS_ACTION: dict[str, str] = {
    "started": "Server berjalan. Gunakan SSH untuk masuk.",
    "stopped": "Server berhenti. Tidak ada tagihan komputasi saat berhenti, storage tetap ditagih.",
    "maintenance": "UpCloud sedang memproses operasi pada server ini.",
    "error": "Server dalam status error. Periksa di hub.upcloud.com sebelum melakukan aksi lain.",
    "pending_delete": "Server sedang dihapus. Aksi lain tidak tersedia.",
}


def status_label(state: str) -> str:
    return STATUS_LABELS.get(state, state or "Tidak diketahui")


def status_hint(state: str) -> str:
    return STATUS_ACTION.get(state, "")


def format_currency(amount: float | None, currency: str = "USD", *, locale: str = "id-ID") -> str:
    """Format mata uang dengan pemisah ribuan Indonesia dan 2 desimal.

    Contoh: 12.5 USD → "USD 12,50" (kode mata uang di depan agar tidak ambigu).
    """
    if amount is None:
        return "—"
    code = (currency or "").upper() or "USD"
    formatted = f"{amount:,.2f}"
    if locale == "id-ID":
        formatted = formatted.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"{code} {formatted}"


def format_credits(value: float | None, currency: str = "USD") -> str:
    if value is None:
        return "Tidak diketahui"
    return format_currency(value, currency)


def format_datetime(value: datetime | None, *, tz: str = "Asia/Jakarta", with_seconds: bool = False) -> str:
    """Format tanggal Indonesia: 29 Nov 2026, 14:05 WIB."""
    if value is None:
        return "—"
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.utc
    local = value.astimezone(zone) if value.tzinfo else value.replace(tzinfo=timezone.utc).astimezone(zone)
    months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    stamp = f"{local.day} {months[local.month - 1]} {local.year}, {local.hour:02d}:{local.minute:02d}"
    if with_seconds:
        stamp += f":{local.second:02d}"
    return f"{stamp} {tz_abbreviation(local)}".strip()


def tz_abbreviation(value: datetime) -> str:
    name = value.tzname() or ""
    return {"+07": "WIB", "+08": "WITA", "+09": "WIT"}.get(name[:3], name)


def format_bytes(value: int | None) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{size:.1f} TB"


def format_memory(mb: int | None) -> str:
    if not mb:
        return "—"
    if mb % 1024 == 0:
        return f"{mb // 1024} GB"
    return f"{mb / 1024:.1f} GB".replace(".", ",")


def format_duration(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds} detik"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} menit {rest} detik" if rest else f"{minutes} menit"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} jam {minutes} menit"


def mask_ip(address: str | None) -> str:
    """Tampilkan IP apa adanya; disediakan agar pemakaian konsisten."""
    return address or "—"
