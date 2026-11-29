"""Konfigurasi Jinja2: filter format yang dipakai semua template.

Semua nilai tampilan (uang, tanggal, ukuran, status) lewat filter di sini agar
tidak ada format yang dikarang di template. Autoescape selalu aktif; tidak ada
`|safe` untuk data pengguna.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs

from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from app.core.formatting import (
    format_currency,
    format_datetime,
    format_duration,
    format_memory,
    status_hint,
    status_label,
)

TEMPLATE_DIR = Path(__file__).parent / "templates"

STATUS_TONES = {
    "started": "success",
    "stopped": "neutral",
    "maintenance": "warning",
    "pending_delete": "warning",
    "error": "danger",
}


def currency(value, code: str = "USD") -> str:
    return format_currency(value, code)


def datetime_id(value, tz: str = "Asia/Jakarta") -> str:
    return format_datetime(value, tz=tz)


def duration(value) -> str:
    return format_duration(value)


def memory(value) -> str:
    return format_memory(value)


def status_text(state: str) -> str:
    return status_label(state)


def status_detail(state: str) -> str:
    return status_hint(state)


def status_tone(state: str) -> str:
    return STATUS_TONES.get(state, "neutral")


def uuid_short(value: str, length: int = 8) -> str:
    if not value:
        return "—"
    return value if len(value) <= length else value[:length]


def mono(value) -> Markup:
    """Nilai teknis dalam monospace; di-escape oleh Jinja."""
    if value in (None, ""):
        return Markup("—")
    return Markup(f'<span class="mono">{escape(value)}</span>')


def plural(count: int, singular: str, plural_form: str) -> str:
    return singular if count == 1 else plural_form


def build_url(path: str, params: dict) -> str:
    """Gabungkan path + query, membuang nilai kosong."""
    clean = {key: value for key, value in params.items() if value not in (None, "")}
    query = urlencode(clean)
    return path + ("?" + query if query else "")


def with_param(url: str, **changes) -> str:
    """Ubah query string pada URL tanpa membuang parameter lain."""
    parts = urlsplit(url)
    params = {key: values[-1] for key, values in parse_qs(parts.query).items()}
    params.update({key: value for key, value in changes.items()})
    return build_url(parts.path, params)


def add_filter(templates: Jinja2Templates) -> None:
    templates.env.filters["currency"] = currency
    templates.env.filters["dt"] = datetime_id
    templates.env.filters["duration"] = duration
    templates.env.filters["memory"] = memory
    templates.env.filters["status_label"] = status_text
    templates.env.filters["status_hint"] = status_detail
    templates.env.filters["status_tone"] = status_tone
    templates.env.filters["uuid_short"] = uuid_short
    templates.env.filters["mono"] = mono
    templates.env.filters["plural"] = plural
    templates.env.globals["build_url"] = build_url
    templates.env.globals["with_param"] = with_param


def build_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    add_filter(templates)
    return templates
