"""Keamanan dashboard web: password argon2, token CSRF, dan rate limit login.

Tiga hal yang dijaga modul ini:

1. **Password** hanya dibandingkan lewat argon2id (`ADMIN_PASSWORD_HASH`), dengan
   verifikasi tiruan saat hash kosong agar waktu respons tidak membocorkan
   konfigurasi.
2. **CSRF** memakai token acak per sesi (disimpan di sesi server-side cookie
   yang ditandatangani) dan dibandingkan dengan `secrets.compare_digest`.
3. **Rate limit** login disimpan di memori proses per `(IP, username)`, dengan
   jendela waktu tetap. Tidak ada data rahasia yang disimpan.
"""

from __future__ import annotations

import math
import secrets
import time
from dataclasses import dataclass, field

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Parameter argon2id: cukup untuk satu admin di VPS kecil (~50ms per verifikasi).
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16)

CSRF_SESSION_KEY = "csrf_token"
CSRF_FORM_FIELD = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"


class PasswordHashError(ValueError):
    """Hash argon2 di .env tidak bisa dibaca."""


def hash_password(password: str) -> str:
    """Buat hash argon2id. Dipakai CLI `hash-password`."""
    if len(password) < 8:
        raise ValueError("Password minimal 8 karakter.")
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Bandingkan password dengan hash. Tidak pernah melempar untuk hash rusak."""
    if not password_hash:
        # Tetap lakukan kerja setara agar waktu respons tidak membocorkan
        # bahwa ADMIN_PASSWORD_HASH kosong.
        _hasher.hash("placeholder-password")
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_matches(expected: str | None, submitted: str | None) -> bool:
    if not expected or not submitted:
        return False
    return secrets.compare_digest(expected, submitted)


# ---------------------------------------------------------------------------
# Rate limit login
# ---------------------------------------------------------------------------
@dataclass
class _Bucket:
    attempts: list[float] = field(default_factory=list)


class LoginRateLimiter:
    """Rate limit jendela tetap per (IP, username).

    Disimpan di memori proses: cukup untuk satu proses uvicorn. Bila aplikasi
    dijalankan multi-worker, tiap worker punya hitungannya sendiri — didokumentasikan
    di README; untuk satu admin, satu worker adalah pengaturan yang disarankan.
    """

    def __init__(self, *, max_attempts: int, window_seconds: float, clock=time.monotonic) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._buckets: dict[tuple[str, str], _Bucket] = {}

    def _key(self, ip: str, username: str) -> tuple[str, str]:
        return (ip or "unknown", (username or "").strip().lower())

    def _prune(self, bucket: _Bucket, now: float) -> None:
        cutoff = now - self.window_seconds
        bucket.attempts = [stamp for stamp in bucket.attempts if stamp > cutoff]

    def is_blocked(self, ip: str, username: str) -> tuple[bool, int]:
        """(diblokir, detik tersisa)."""
        now = self._clock()
        bucket = self._buckets.get(self._key(ip, username))
        if bucket is None:
            return False, 0
        self._prune(bucket, now)
        if len(bucket.attempts) < self.max_attempts:
            return False, 0
        oldest = min(bucket.attempts)
        remaining = max(self.window_seconds - (now - oldest), 0.0)
        return True, int(math.ceil(remaining))

    def record_failure(self, ip: str, username: str) -> None:
        now = self._clock()
        bucket = self._buckets.setdefault(self._key(ip, username), _Bucket())
        self._prune(bucket, now)
        bucket.attempts.append(now)

    def reset(self, ip: str, username: str) -> None:
        self._buckets.pop(self._key(ip, username), None)

    def attempts_left(self, ip: str, username: str) -> int:
        now = self._clock()
        bucket = self._buckets.get(self._key(ip, username))
        if bucket is None:
            return self.max_attempts
        self._prune(bucket, now)
        return max(self.max_attempts - len(bucket.attempts), 0)

    def clear(self) -> None:
        """Untuk test: kosongkan semua hitungan."""
        self._buckets.clear()
