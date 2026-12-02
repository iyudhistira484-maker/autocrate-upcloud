"""Endpoint `/metrics` untuk Prometheus.

Endpoint ini **tidak** memakai login cookie: Prometheus biasanya tidak bisa
mengelola sesi. Pengamannya token statis di header
`Authorization: Bearer <METRICS_TOKEN>` (atau `?token=`, untuk scrape yang
tidak bisa memasang header).

Bila `METRICS_ENABLED=false` atau `METRICS_TOKEN` kosong, rute tidak didaftarkan
sama sekali sehingga hasilnya 404 — sama seperti path yang tidak pernah ada.
"""

from __future__ import annotations

import asyncio
import hmac

from fastapi import APIRouter, Request, Response

from app.core.config import Settings

router = APIRouter(tags=["metrik"])


def _token_cocok(diberikan: str, diharapkan: str) -> bool:
    return bool(diberikan) and hmac.compare_digest(diberikan, diharapkan)


def daftarkan(app, settings: Settings) -> bool:  # noqa: ANN001
    """Daftarkan `/metrics` bila diizinkan. Mengembalikan True bila terdaftar."""
    diharapkan = settings.metrics_token.get_secret_value()
    if not settings.metrics_enabled or not diharapkan:
        return False

    path = settings.metrics_path or "/metrics"

    @app.get(path, include_in_schema=False)
    async def metrik(request: Request) -> Response:  # pragma: no cover - tipis
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if not token:
            token = request.query_params.get("token", "")

        if not _token_cocok(token, diharapkan):
            return Response(
                content="butuh token metrik\n",
                status_code=401,
                media_type="text/plain",
                headers={"WWW-Authenticate": 'Bearer realm="metrics"'},
            )

        pengumpul = getattr(app.state, "metrics", None)
        if pengumpul is None:
            return Response(content="metrik belum siap\n", status_code=503, media_type="text/plain")

        # Isi gauge yang butuh database tanpa memblokir event loop.
        pengisi = getattr(app.state, "metrics_filler", None)
        if pengisi is not None:
            try:
                await asyncio.to_thread(pengisi)
            except Exception:  # metrik tidak boleh gagal hanya karena DB sibuk
                pass

        isi, tipe = pengumpul.render()
        return Response(content=isi, media_type=tipe)

    return True
