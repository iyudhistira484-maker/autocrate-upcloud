"""Validasi input yang dipakai bersama oleh bot dan web.

Semua fungsi melempar `ValidationError` dengan pesan Indonesia yang menyebut
aturan yang dilanggar, agar UI dapat menampilkannya di bawah field terkait.
"""

from __future__ import annotations

import base64
import binascii
import re

from app.core.errors import ValidationError

HOSTNAME_LABEL = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")
HOSTNAME_TOTAL_MAX = 253
SSH_KEY_TYPES = (
    "ssh-ed25519",
    "ssh-rsa",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
)
UUID_V4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
UPC_BAD_HOSTNAME_CHARS = re.compile(r"[^a-z0-9.-]")

MIN_STORAGE_GB = 10
MAX_STORAGE_GB = 2048


def normalize_hostname(value: str) -> str:
    """Validasi hostname RFC 1123 dan kembalikan bentuk huruf kecil.

    UpCloud menerima FQDN maupun label tunggal. Yang dilarang: spasi, garis
    bawah, label kosong, label > 63 karakter, total > 253, tanda hubung di
    awal/akhir label, dan karakter selain huruf/angka/titik/tanda hubung.
    """
    raw = (value or "").strip().lower()
    if not raw:
        raise ValidationError("Hostname wajib diisi.", field="hostname")
    if len(raw) > HOSTNAME_TOTAL_MAX:
        raise ValidationError(f"Hostname maksimal {HOSTNAME_TOTAL_MAX} karakter.", field="hostname")
    if raw.endswith("."):
        raw = raw[:-1]
    if " " in raw or "_" in raw:
        raise ValidationError(
            "Hostname tidak boleh memuat spasi atau garis bawah. Gunakan huruf, angka, titik, dan tanda hubung.",
            field="hostname",
        )
    if not raw or raw.startswith(".") or ".." in raw:
        raise ValidationError("Hostname tidak valid: ada label kosong.", field="hostname")
    labels = raw.split(".")
    if len(labels) < 1:
        raise ValidationError("Hostname tidak valid.", field="hostname")
    for label in labels:
        if not HOSTNAME_LABEL.match(label):
            raise ValidationError(
                "Setiap bagian hostname harus 1-63 karakter, huruf/angka/tanda hubung, "
                "dan tidak diawali atau diakhiri tanda hubung.",
                field="hostname",
            )
    if labels[-1].isdigit():
        raise ValidationError("Bagian akhir hostname tidak boleh hanya angka.", field="hostname")
    return raw


# Nama alternatif yang lebih eksplisit untuk pemakaian di handler.
validate_hostname = normalize_hostname


def validate_storage_size(value: str | int, *, minimum: int = MIN_STORAGE_GB) -> int:
    try:
        size = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError("Ukuran storage harus angka bulat (GB).", field="storage_size_gb") from None
    minimum = max(minimum, MIN_STORAGE_GB)
    if size < minimum:
        raise ValidationError(
            f"Ukuran storage minimal {minimum} GB untuk template ini.", field="storage_size_gb"
        )
    if size > MAX_STORAGE_GB:
        raise ValidationError(f"Ukuran storage maksimal {MAX_STORAGE_GB} GB.", field="storage_size_gb")
    return size


def _validate_single_ssh_key(key: str, index: int) -> str:
    parts = key.strip().split()
    if len(parts) < 2:
        raise ValidationError(
            f"SSH key baris {index} tidak valid: format harus '<tipe> <base64> [komentar]'.",
            field="ssh_public_keys",
        )
    key_type, blob = parts[0], parts[1]
    if key_type not in SSH_KEY_TYPES:
        raise ValidationError(
            f"SSH key baris {index} memakai tipe {key_type!r} yang tidak didukung. "
            f"Gunakan salah satu: {', '.join(SSH_KEY_TYPES[:3])}.",
            field="ssh_public_keys",
        )
    if len(blob) < 20 or len(blob) > 16_384:
        raise ValidationError(
            f"SSH key baris {index} tidak valid: bagian base64 terlalu pendek atau terlalu panjang.",
            field="ssh_public_keys",
        )
    try:
        decoded = base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError(
            f"SSH key baris {index} bukan base64 yang valid.", field="ssh_public_keys"
        ) from None
    if not decoded:
        raise ValidationError(f"SSH key baris {index} kosong setelah didekode.", field="ssh_public_keys")
    if parts[0] == "ssh-rsa" and len(decoded) < 128:
        raise ValidationError(
            f"SSH key baris {index} tampak terlalu pendek untuk RSA (minimal 1024 bit).",
            field="ssh_public_keys",
        )
    return " ".join(parts)


def validate_ssh_public_keys(keys: list[str]) -> tuple[str, ...]:
    cleaned = [line.strip() for line in keys if line and line.strip()]
    if not cleaned:
        return ()
    validated = [_validate_single_ssh_key(key, index) for index, key in enumerate(cleaned, start=1)]
    if len(set(validated)) != len(validated):
        raise ValidationError("Ada SSH key yang sama dimasukkan lebih dari sekali.", field="ssh_public_keys")
    if len(validated) > 32:
        raise ValidationError("Maksimal 32 SSH key per VPS.", field="ssh_public_keys")
    return tuple(validated)


def validate_uuid_v4(value: str, *, field: str = "uuid") -> str:
    candidate = (value or "").strip().lower()
    if not UUID_V4.match(candidate):
        raise ValidationError(f"{field} bukan UUID v4 yang valid.", field=field)
    return candidate


def validate_plan_name(value: str) -> str:
    candidate = (value or "").strip()
    # Plan divalidasi ulang terhadap daftar API; di sini hanya bentuknya.
    # `VERIFIKASI`: contoh nama plan resmi memuat "x" dan "-" (1xCPU-1GB),
    # jadi huruf besar, angka, titik, garis bawah, dan tanda hubung diizinkan.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", candidate):
        raise ValidationError("Nama plan tidak valid.", field="plan")
    return candidate


def validate_zone_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,14}[a-z0-9]", candidate):
        raise ValidationError("ID zone tidak valid.", field="zone")
    return candidate


def validate_title(value: str, *, field: str = "title") -> str:
    candidate = " ".join((value or "").split())
    if not candidate:
        raise ValidationError("Judul wajib diisi.", field=field)
    if len(candidate) > 100:
        raise ValidationError("Judul maksimal 100 karakter.", field=field)
    if any(ord(ch) < 32 for ch in candidate):
        raise ValidationError("Judul memuat karakter kontrol.", field=field)
    return candidate


def validate_preset_name(value: str) -> str:
    candidate = " ".join((value or "").split())
    if not 2 <= len(candidate) <= 60:
        raise ValidationError("Nama preset harus 2-60 karakter.", field="name")
    return candidate
