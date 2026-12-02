"""Enkripsi token akun UpCloud untuk disimpan di database.

Token API adalah kunci akun: siapa pun yang memegangnya bisa membuat dan
menghapus VPS. Karena itu token untuk multi-akun **tidak** ditulis apa adanya ke
SQLite (berkas dan backup-nya mudah tersebar), melainkan dienkripsi dengan
Fernet (AES-128-CBC + HMAC-SHA256, terautentikasi).

Kunci diambil dari `ACCOUNTS_ENCRYPTION_KEY` dan **terpisah** dari
`SESSION_SECRET`: mengganti kunci sesi (yang dianjurkan bila bocor) tidak boleh
membuat semua token akun harus diisi ulang.

Kunci bisa diberikan dalam dua bentuk:
- kunci Fernet siap pakai (44 karakter base64),
- frasa acak apa pun >= 32 karakter, diturunkan menjadi kunci Fernet dengan
  SHA-256 (deterministik, supaya kunci yang sama selalu membuka data yang sama).
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken

MIN_KEY_LENGTH = 32


class TokenCipherError(Exception):
    """Kunci salah/berubah atau data rusak. Pesan tidak pernah memuat token."""


@dataclass(frozen=True)
class TokenCipher:
    """Enkripsi/dekripsi token akun.

    Tidak pernah menyimpan atau mencetak plaintext; `repr` hanya menyebut apakah
    kunci sudah dikonfigurasi.
    """

    _fernet: Fernet

    @classmethod
    def from_key(cls, raw_key: str) -> "TokenCipher":
        key = (raw_key or "").strip()
        if len(key) < MIN_KEY_LENGTH:
            raise TokenCipherError(
                f"ACCOUNTS_ENCRYPTION_KEY minimal {MIN_KEY_LENGTH} karakter "
                "(buat dengan: python -m app.core.cli gen-secret)."
            )
        # Kunci Fernet yang sah: base64 URL-safe 32 byte => 44 karakter.
        if len(key) == 44:
            try:
                return cls(Fernet(key.encode()))
            except (ValueError, TypeError):
                pass  # bukan kunci Fernet: turunkan dari frasa
        derived = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
        return cls(Fernet(derived))

    @classmethod
    def generate_key(cls) -> str:
        """Kunci Fernet baru untuk `ACCOUNTS_ENCRYPTION_KEY`."""
        return Fernet.generate_key().decode()

    def encrypt(self, token: str) -> str:
        if not token:
            raise TokenCipherError("Token akun tidak boleh kosong.")
        return self._fernet.encrypt(token.encode()).decode()

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError) as error:
            raise TokenCipherError(
                "Token akun tidak bisa didekripsi: ACCOUNTS_ENCRYPTION_KEY berbeda "
                "dari saat token disimpan. Isi ulang token akun tersebut."
            ) from error

    def __repr__(self) -> str:  # jangan pernah membocorkan kunci
        return "TokenCipher(<terkonfigurasi>)"


def token_hint(token: str) -> str:
    """Empat karakter terakhir untuk ditampilkan (`…a1b2`), tanpa membocorkan isi."""
    token = (token or "").strip()
    if len(token) <= 4:
        return "…"
    return f"…{token[-4:]}"


def mask_token(token: str) -> str:
    """Bentuk aman untuk log: hanya panjang dan 4 karakter akhir."""
    token = (token or "").strip()
    return f"<token {len(token)} karakter, akhiran {token_hint(token)}>"
