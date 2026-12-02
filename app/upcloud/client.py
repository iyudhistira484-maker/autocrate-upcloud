"""Client HTTP untuk UpCloud API 1.3.

Tanggung jawab client HANYA transport: header autentikasi, timeout, retry untuk
request idempoten, dan pengubahan respons error menjadi `UpCloudError`.
Tidak ada aturan bisnis di sini (lihat `service.py`).

Aturan retry (docs/ARCHITECTURE.md §4):
- Hanya GET yang diulang otomatis.
- Ulangi pada timeout jaringan, HTTP 429, dan 5xx.
- Backoff eksponensial + jitter, maksimal `upcloud_max_retries` percobaan ulang.
- POST/PUT/DELETE tidak pernah diulang di sini. Pembuatan server tidak boleh
  diulang tanpa memastikan server belum terbuat.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any, Final, Mapping

import httpx

from app.core.config import Settings
from app.core.errors import (
    UpCloudAuthError,
    UpCloudError,
    UpCloudRateLimitError,
    UpCloudUnavailableError,
    error_from_response,
)

logger = logging.getLogger(__name__)

IDEMPOTENT_METHODS: Final[frozenset[str]] = frozenset({"GET", "HEAD"})
RETRY_STATUS_CODES: Final[frozenset[int]] = frozenset({429, 500, 502, 503, 504})
MAX_PAGES: Final[int] = 50
PAGE_SIZE: Final[int] = 100


class UpCloudClient:
    """Pembungkus httpx.AsyncClient untuk API UpCloud."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Any = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._base_url = settings.upcloud_api_base_url.rstrip("/")
        self._sleep = sleep
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(settings.upcloud_timeout_seconds),
            transport=transport,
            headers={
                "Accept": "application/json",
                "User-Agent": "autocrate-upcloud/1.0",
            },
            follow_redirects=False,
        )

    # ------------------------------------------------------------- lifecycle
    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "UpCloudClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------- public API
    async def get(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        return await self._request("GET", path, params=params, retry=retry)

    async def post(
        self,
        path: str,
        *,
        json: Mapping[str, Any] | None = None,
        retry: bool = False,
    ) -> dict[str, Any]:
        return await self._request("POST", path, json=json, retry=retry)

    async def put(
        self,
        path: str,
        *,
        json: Mapping[str, Any] | None = None,
        retry: bool = False,
    ) -> dict[str, Any]:
        return await self._request("PUT", path, json=json, retry=retry)

    async def delete(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        retry: bool = False,
    ) -> dict[str, Any]:
        return await self._request("DELETE", path, params=params, retry=retry)

    async def iter_all_pages(
        self,
        path: str,
        collection_key: str,
        item_key: str,
        *,
        params: Mapping[str, Any] | None = None,
        paginated: bool = False,
    ) -> list[dict[str, Any]]:
        """Ambil daftar dari endpoint koleksi UpCloud.

        `paginated=True` hanya untuk endpoint yang **memang** mendukung
        `limit`/`offset` (didokumentasikan untuk `GET /server`). Endpoint daftar
        lain — zone, plan, template, storage, price — tidak mendukungnya:
        UpCloud menjawab **404 NOT_FOUND** untuk `/zone` dan `/plan` bila diberi
        parameter asing. Kesalahan itulah yang membuat wizard tidak bisa memuat
        zone/plan dan pembuatan VPS selalu gagal.
        """
        if not paginated:
            payload = await self.get(path, params=params)
            return _extract_list(payload, collection_key, item_key)

        results: list[dict[str, Any]] = []
        offset = 0
        for _ in range(MAX_PAGES):
            page_params = dict(params or {})
            page_params["limit"] = PAGE_SIZE
            page_params["offset"] = offset
            payload = await self.get(path, params=page_params)
            page = _extract_list(payload, collection_key, item_key)
            if not page:
                break
            results.extend(page)
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
        return results

    # ------------------------------------------------------------- internals
    def _headers(self) -> dict[str, str]:
        token = self._settings.upcloud_token
        if not token:
            raise UpCloudAuthError(
                status_code=None,
                error_code="TOKEN_MISSING",
            )
        return {"Authorization": f"Bearer {token}"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Mapping[str, Any] | None = None,
        retry: bool,
    ) -> dict[str, Any]:
        normalized_path = path if path.startswith("/") else f"/{path}"
        attempts_allowed = 1
        if retry and method.upper() in IDEMPOTENT_METHODS:
            attempts_allowed = 1 + max(0, self._settings.upcloud_max_retries)

        last_error: UpCloudError | None = None
        for attempt in range(attempts_allowed):
            try:
                response = await self._client.request(
                    method,
                    normalized_path,
                    params=params,
                    json=json,
                    headers=self._headers(),
                )
            except httpx.TimeoutException as exc:
                last_error = UpCloudUnavailableError(
                    error_code="CLIENT_TIMEOUT",
                    detail="Batas waktu permintaan ke UpCloud terlampaui. Coba lagi.",
                )
                logger.warning("timeout %s %s (percobaan %s): %s", method, normalized_path, attempt + 1, type(exc).__name__)
            except httpx.HTTPError as exc:
                last_error = UpCloudUnavailableError(
                    error_code="CLIENT_TRANSPORT_ERROR",
                    detail="Koneksi ke UpCloud gagal. Periksa jaringan keluar server ini.",
                )
                logger.warning("transport error %s %s: %s", method, normalized_path, type(exc).__name__)
            else:
                if response.status_code in RETRY_STATUS_CODES and attempt + 1 < attempts_allowed:
                    last_error = error_from_response(response.status_code, _safe_json(response))
                    logger.warning(
                        "HTTP %s pada %s %s, akan dicoba ulang (%s/%s)",
                        response.status_code,
                        method,
                        normalized_path,
                        attempt + 1,
                        attempts_allowed - 1,
                    )
                else:
                    return self._handle_response(method, normalized_path, response)
            if attempt + 1 < attempts_allowed:
                await self._sleep(self._backoff_delay(attempt, last_error))

        assert last_error is not None  # pragma: no cover - loop selalu mengisi
        raise last_error

    def _backoff_delay(self, attempt: int, error: UpCloudError | None) -> float:
        base = self._settings.upcloud_backoff_base_seconds
        delay = base * (2**attempt)
        # Jitter 0-25% agar beberapa request tidak menghantam UpCloud bersamaan.
        delay *= 1 + random.random() * 0.25
        if isinstance(error, UpCloudRateLimitError):
            delay *= 2
        return min(delay, 30.0)

    def _handle_response(self, method: str, path: str, response: httpx.Response) -> dict[str, Any]:
        if response.status_code in RETRY_STATUS_CODES:
            # Percobaan terakhir pada kode yang bisa diulang.
            payload = _safe_json(response)
            error = error_from_response(response.status_code, payload)
            logger.error(
                "%s %s gagal: HTTP %s %s body=%r",
                method,
                path,
                response.status_code,
                error.error_code,
                _cuplikan(response),
            )
            raise error.dengan_konteks(path, _cuplikan(response))

        if response.status_code >= 400:
            payload = _safe_json(response)
            error = error_from_response(response.status_code, payload)
            logger.warning(
                "%s %s gagal: HTTP %s %s body=%r",
                method,
                path,
                response.status_code,
                error.error_code or "-",
                _cuplikan(response),
            )
            raise error.dengan_konteks(path, _cuplikan(response))

        if response.status_code == 204 or not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise UpCloudUnavailableError(
                error_code="INVALID_JSON",
                detail="Respons UpCloud tidak dapat dibaca. Coba lagi beberapa saat.",
            ) from exc
        if not isinstance(payload, dict):
            raise UpCloudUnavailableError(
                error_code="UNEXPECTED_PAYLOAD",
                detail="Bentuk respons UpCloud tidak sesuai. Coba lagi beberapa saat.",
            )
        return payload


def _cuplikan(response: httpx.Response) -> str | None:
    """Potongan body galat untuk pesan/log.

    Sengaja dipotong pendek dan tanpa header: cukup untuk membedakan 404 dari
    gateway (HTML/kosong) dengan 404 dari API (JSON berisi `error_code`).
    """
    try:
        teks = response.text or ""
    except Exception:  # pragma: no cover - body tidak terbaca
        return None
    teks = " ".join(teks.split())
    if not teks:
        return f"(body kosong, content-type {response.headers.get('content-type', '-')})"
    if "token" in teks.lower():
        return "(disembunyikan)"
    return teks[:160]


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _extract_list(payload: dict[str, Any], collection_key: str, item_key: str) -> list[dict[str, Any]]:
    collection = payload.get(collection_key)
    if not isinstance(collection, dict):
        return []
    items = collection.get(item_key)
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]
