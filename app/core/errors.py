"""Kesalahan aplikasi dan pemetaan error UpCloud.

Aturan: pesan yang sampai ke pengguna selalu menjelaskan penyebab dan solusi,
dan tidak pernah memuat token, header, atau body mentah dari UpCloud.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Kesalahan dasar yang aman ditampilkan ke pengguna."""

    code = "APP_ERROR"
    http_status = 400

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            data["detail"] = self.detail
        return data


class ForbiddenError(AppError):
    """Akses/CSRF ditolak: 403, bukan 400."""

    code = "FORBIDDEN"
    http_status = 403


class ValidationError(AppError):
    code = "VALIDATION_ERROR"
    http_status = 422

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


# ---------------------------------------------------------------------------
# UpCloud
# ---------------------------------------------------------------------------
class DryRunBlockedError(AppError):
    """Aksi tidak dijalankan karena DRY_RUN (bukan kegagalan UpCloud)."""

    code = "DRY_RUN_BLOCKED"
    http_status = 409


class UpCloudError(AppError):
    code = "UPCLOUD_ERROR"
    http_status = 502

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail)
        self.status_code = status_code
        self.error_code = error_code
        # Diisi client: jalur API dan cuplikan body galat. Tanpa ini, pesan
        # seperti "tidak menemukan NOT_FOUND" tidak bisa ditindaklanjuti.
        self.path: str | None = None
        self.upstream: str | None = None

    def dengan_konteks(self, path: str | None, upstream: str | None) -> "UpCloudError":
        """Lampirkan jalur API + cuplikan respons upstream ke pesan galat."""
        self.path = path
        self.upstream = upstream
        if path and path not in (self.detail or ""):
            tambahan = f"Endpoint: {path}."
            if upstream:
                tambahan += f" Jawaban UpCloud: {upstream}"
            self.detail = f"{self.detail} {tambahan}" if self.detail else tambahan
        return self


class UpCloudAuthError(UpCloudError):
    code = "UPCLOUD_AUTH_FAILED"
    http_status = 502

    def __init__(self, *, status_code: int | None = 401, error_code: str | None = None) -> None:
        super().__init__(
            "Token API UpCloud tidak valid atau kedaluwarsa.",
            status_code=status_code,
            error_code=error_code,
            detail="Periksa UPCLOUD_API_TOKEN di .env, lalu jalankan ulang aplikasi.",
        )


class UpCloudPaymentError(UpCloudError):
    code = "UPCLOUD_PAYMENT_REQUIRED"
    http_status = 402

    def __init__(self, *, status_code: int | None = 402, error_code: str | None = None) -> None:
        super().__init__(
            "Saldo akun UpCloud tidak mencukupi untuk aksi ini.",
            status_code=status_code,
            error_code=error_code,
            detail="Tambah kredit di hub.upcloud.com lalu coba lagi.",
        )


class UpCloudForbiddenError(UpCloudError):
    code = "UPCLOUD_FORBIDDEN"
    http_status = 403

    def __init__(
        self,
        *,
        status_code: int | None = 403,
        error_code: str | None = None,
        zone: str | None = None,
    ) -> None:
        """403 tidak selalu soal token.

        Akun trial ditolak UpCloud di sebagian zone dengan
        `ZONE_FORBIDDEN_IN_TRIAL`. Menyuruh pengguna memeriksa token saat
        penyebabnya zona hanya membuang waktu.
        """
        if error_code == "ZONE_FORBIDDEN_IN_TRIAL" or error_code == "ZONE_FORBIDDEN":
            tujuan = f"zone {zone}" if zone else "zone ini"
            pesan = f"UpCloud menolak {tujuan} untuk akun Anda."
            detail = (
                "Akun trial hanya bisa membuat VPS di sebagian zone. "
                "Coba zone lain di daftar wizard, atau upgrade akun di "
                "hub.upcloud.com untuk memakai semua zone. Ini bukan masalah token API."
            )
        else:
            pesan = "Token API tidak punya izin untuk aksi ini."
            detail = "Periksa hak akses token di hub.upcloud.com/account/api-tokens."
        super().__init__(pesan, status_code=status_code, error_code=error_code, detail=detail)
        self.zone = zone


class UpCloudNotFoundError(UpCloudError):
    code = "UPCLOUD_NOT_FOUND"
    http_status = 404

    def __init__(
        self,
        *,
        status_code: int | None = 404,
        error_code: str | None = None,
        objek: str | None = None,
        langkah: str | None = None,
        konteks: str | None = None,
        petunjuk: str | None = None,
    ) -> None:
        """Pesan menyesuaikan konteks.

        Dua bentuk:
        - `objek=...` → ada yang tidak ditemukan (sebut apa: VPS, storage,
          template, zone).
        - `langkah=...` → UpCloud menolak sebuah **aksi** (mis. membuat server).

        Pesan lama ("kemungkinan sudah dihapus") dipakai untuk keduanya dan
        menyesatkan saat pengguna sedang *membuat* VPS.
        """
        if objek:
            pesan = f"UpCloud tidak menemukan {objek} (404)."
            detail = petunjuk or "Muat ulang data dari UpCloud lalu ulangi."
        elif langkah:
            pesan = f"UpCloud menolak saat {langkah} (404)."
            bagian = [
                f"Yang dikirim: {konteks}." if konteks else "",
                petunjuk or "Periksa zona, plan, dan template OS yang dipilih.",
            ]
            detail = " ".join(b for b in bagian if b)
        else:
            pesan = "UpCloud menolak permintaan ini (404)."
            detail = petunjuk or "Muat ulang data dari UpCloud, lalu ulangi."
        super().__init__(pesan, status_code=status_code, error_code=error_code, detail=detail)


class UpCloudConflictError(UpCloudError):
    code = "UPCLOUD_CONFLICT"
    http_status = 409

    def __init__(self, *, status_code: int | None = 409, error_code: str | None = None, detail: str | None = None) -> None:
        super().__init__(
            "Status VPS tidak mendukung aksi ini.",
            status_code=status_code,
            error_code=error_code,
            detail=detail or "Muat ulang detail VPS lalu jalankan aksi yang sesuai dengan statusnya.",
        )


class UpCloudBadRequestError(UpCloudError):
    code = "UPCLOUD_BAD_REQUEST"
    http_status = 400

    def __init__(self, *, status_code: int | None = 400, error_code: str | None = None, detail: str | None = None) -> None:
        super().__init__(
            "UpCloud menolak permintaan karena konfigurasi tidak valid.",
            status_code=status_code,
            error_code=error_code,
            detail=detail or "Periksa zone, plan, template, ukuran storage, dan SSH key.",
        )


class UpCloudRateLimitError(UpCloudError):
    code = "UPCLOUD_RATE_LIMITED"
    http_status = 429

    def __init__(self, *, status_code: int | None = 429, error_code: str | None = None, detail: str | None = None) -> None:
        super().__init__(
            "Permintaan ke UpCloud dibatasi (terlalu banyak).",
            status_code=status_code,
            error_code=error_code,
            detail=detail or "Tunggu beberapa saat lalu coba lagi.",
        )


class UpCloudUnavailableError(UpCloudError):
    code = "UPCLOUD_UNAVAILABLE"
    http_status = 503

    def __init__(self, *, status_code: int | None = None, error_code: str | None = None, detail: str | None = None) -> None:
        super().__init__(
            "UpCloud tidak merespons dengan benar.",
            status_code=status_code,
            error_code=error_code,
            detail=detail or "Coba lagi beberapa saat. Tidak ada perubahan yang dilakukan.",
        )


# ---------------------------------------------------------------------------
# Aturan bisnis
# ---------------------------------------------------------------------------
class QuotaExceededError(AppError):
    code = "QUOTA_EXCEEDED"
    http_status = 409


class InsufficientCreditsError(AppError):
    code = "INSUFFICIENT_CREDITS"
    http_status = 402


class CostLimitError(AppError):
    code = "COST_LIMIT_EXCEEDED"
    http_status = 409


class DuplicateRequestError(AppError):
    code = "DUPLICATE_REQUEST"
    http_status = 409

    def __init__(self, message: str = "Permintaan ini sudah diproses.", *, server_uuid: str | None = None) -> None:
        super().__init__(message)
        self.server_uuid = server_uuid


class ServerStateTimeoutError(AppError):
    code = "SERVER_STATE_TIMEOUT"
    http_status = 504


class NotConfiguredError(AppError):
    code = "NOT_CONFIGURED"
    http_status = 503


# ---------------------------------------------------------------------------
# Pemetaan respons UpCloud
# ---------------------------------------------------------------------------
# Kode error UpCloud yang punya arti khusus. Dataset lengkap tidak tersedia
# secara pasti di dokumentasi publik, jadi hanya kode yang terdokumentasi dan
# yang relevan untuk aplikasi ini yang dipetakan secara eksplisit.
_AUTH_CODES = {
    "AUTHENTICATION_FAILED",
    "TOKEN_NOT_FOUND",
    "TOKEN_EXPIRED",
    "UNAUTHORIZED",
    "INVALID_TOKEN",
}
_CONFLICT_CODES = {
    "SERVER_STATE_ILLEGAL",
    "SERVER_STATE_CONFLICT",
    "SERVER_ALREADY_STARTED",
    "SERVER_ALREADY_STOPPED",
    "SERVER_IS_STARTED",
    "SERVER_IS_STOPPED",
    "ACTION_NOT_ALLOWED",
}
_BAD_REQUEST_CODES = {
    "INVALID_REQUEST",
    "VALIDATION_ERROR",
    "ZONE_NOT_FOUND",
    "ZONE_UNAVAILABLE",
    "PLAN_NOT_FOUND",
    "PLAN_NOT_AVAILABLE",
    "STORAGE_NOT_FOUND",
    "STORAGE_SIZE_INVALID",
    "HOSTNAME_INVALID",
    "SSH_KEY_INVALID",
    "RESOURCE_LIMIT_REACHED",
}


_NAMA_OBJEK_404 = {
    "SERVER_NOT_FOUND": "VPS",
    "STORAGE_NOT_FOUND": "storage/template",
    "ZONE_NOT_FOUND": "zone",
    "ZONE_DOES_NOT_EXIST": "zone",
    "HOST_NOT_FOUND": "host",
    "IP_ADDRESS_NOT_FOUND": "alamat IP",
    "TAG_NOT_FOUND": "tag",
    "RESOURCE_NOT_FOUND": "sumber daya",
}


_PETUNJUK_404 = {
    "NOT_FOUND": (
        "Kode ini generik: UpCloud tidak menyebut objek mana yang hilang, jadi "
        "kemungkinan besar masalahnya di jalur API atau token, bukan di pilihan "
        "zone/OS. Kirim /diagnosa — perintah itu memeriksa tiap endpoint dan "
        "menunjuk mana yang gagal. Bila /list juga gagal, cek "
        "UPCLOUD_API_BASE_URL (harus https://api.upcloud.com/1.3) dan "
        "UPCLOUD_API_TOKEN di .env."
    ),
    "SERVER_NOT_FOUND": (
        "VPS ini sudah tidak ada. Muat ulang daftar dari /list — data lama "
        "bisa tertinggal setelah VPS dihapus dari hub.upcloud.com."
    ),
    "STORAGE_NOT_FOUND": (
        "Storage atau template OS tidak ada. Bisa jadi template sudah ditarik "
        "UpCloud, atau VPS-nya dibuat di zona lain. Pilih ulang template OS."
    ),
    "ZONE_NOT_FOUND": "Zone ini tidak tersedia lagi. Pilih zone lain.",
    "ZONE_DOES_NOT_EXIST": "Zone ini tidak tersedia lagi. Pilih zone lain.",
}


def _zona_dari_pesan(message: str | None) -> str | None:
    """Ambil id zone dari `error_message` UpCloud, mis. "... sg-sin1 is not available ..."."""
    if not message:
        return None
    for bagian in message.replace(".", " ").split():
        bersih = bagian.replace("-", "")
        # id zone berbentuk "xx-yyy1" (fi-hel1, sg-sin1, de-fra1).
        if (
            bagian.count("-") == 1
            and len(bersih) >= 5
            and bersih.isalnum()
            and bagian.islower()
            and not bersih.isdigit()
        ):
            return bagian
    return None


def _objek_404(error_code: str | None) -> str | None:
    """Nama objek yang tidak ditemukan, dari kode galat UpCloud.

    Hanya kode yang dikenal yang diterjemahkan. Kode generik seperti
    `NOT_FOUND` tidak memberi tahu objek apa pun, jadi dikembalikan `None`
    agar pesan tidak berbunyi "tidak menemukan NOT_FOUND".
    """
    if not error_code:
        return None
    return _NAMA_OBJEK_404.get(error_code)


def error_from_response(status_code: int, payload: Any) -> UpCloudError:
    """Terjemahkan respons error UpCloud HTTP menjadi UpCloudError.

    `payload` adalah body JSON yang sudah di-parse (boleh None / bukan dict).
    Hanya `error_code` (bila aman) yang diteruskan; `error_message` dari
    UpCloud tidak ditampilkan ke pengguna karena bisa memuat UUID internal.
    """
    error_code: str | None = None
    message: str | None = None
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            raw_code = err.get("error_code")
            raw_message = err.get("error_message")
            if isinstance(raw_code, str) and raw_code.strip():
                error_code = raw_code.strip()
            if isinstance(raw_message, str) and raw_message.strip():
                message = raw_message.strip()

    # Pesan UpCloud hanya dipakai bila pendek dan tidak memuat data sensitif.
    safe_detail = message if message and len(message) <= 200 and "token" not in message.lower() else None

    if status_code == 401 or (error_code or "") in _AUTH_CODES:
        return UpCloudAuthError(status_code=status_code, error_code=error_code)
    if status_code == 402:
        return UpCloudPaymentError(status_code=status_code, error_code=error_code)
    if status_code == 403:
        return UpCloudForbiddenError(
            status_code=status_code,
            error_code=error_code,
            zone=_zona_dari_pesan(message),
        )
    if status_code == 404:
        # `error_code` adalah informasi paling berguna: SERVER_NOT_FOUND vs
        # STORAGE_NOT_FOUND vs ZONE_NOT_FOUND. Tanpa ini pengguna hanya melihat
        # "kemungkinan sudah dihapus" untuk semua kasus.
        return UpCloudNotFoundError(
            status_code=status_code,
            error_code=error_code,
            objek=_objek_404(error_code),
            petunjuk=_PETUNJUK_404.get(
                error_code or "", "Muat ulang data dari UpCloud, lalu ulangi."
            ),
        )
    if status_code == 429:
        return UpCloudRateLimitError(status_code=status_code, error_code=error_code, detail=safe_detail)
    if (error_code or "") in _CONFLICT_CODES:
        return UpCloudConflictError(status_code=status_code, error_code=error_code, detail=safe_detail)
    if (error_code or "") in _BAD_REQUEST_CODES or status_code == 400:
        return UpCloudBadRequestError(status_code=status_code, error_code=error_code, detail=safe_detail)
    if status_code == 409:
        return UpCloudConflictError(status_code=status_code, error_code=error_code, detail=safe_detail)
    if status_code >= 500:
        return UpCloudUnavailableError(status_code=status_code, error_code=error_code, detail=safe_detail)
    return UpCloudError(
        "Permintaan ke UpCloud gagal.",
        status_code=status_code,
        error_code=error_code,
        detail=safe_detail or "Coba lagi beberapa saat.",
    )
