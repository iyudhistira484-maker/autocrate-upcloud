"""Endpoint webhook Telegram.

Bot berjalan di proses yang sama dengan dashboard saat `TELEGRAM_USE_WEBHOOK=true`.
Kalau tidak, Telegram akan mengirim update ke URL yang tidak ada dan bot diam.

Keamanan:

- path rahasia (`TELEGRAM_WEBHOOK_PATH`), bukan `/webhook` yang mudah ditebak;
- header `X-Telegram-Bot-Api-Secret-Token` harus sama dengan
  `TELEGRAM_WEBHOOK_SECRET` (Telegram mengirimnya sejak Bot API 6.0);
- body divalidasi sebagai `Update` aiogram, bukan JSON bebas;
- tidak ada token di URL maupun log.
"""

from __future__ import annotations

import hmac
import logging

from aiogram.types import Update
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import Settings

logger = logging.getLogger(__name__)
router = APIRouter()

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def _secret_ok(settings: Settings, provided: str | None) -> bool:
    expected = settings.telegram_webhook_secret.get_secret_value()
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


@router.post("/{path:path}", include_in_schema=False)
async def telegram_webhook(request: Request, path: str) -> Response:
    """Terima satu update dari Telegram dan teruskan ke dispatcher."""
    settings: Settings = request.app.state.settings
    expected_path = settings.telegram_webhook_path.lstrip("/")
    dispatcher = getattr(request.app.state, "bot_dispatcher", None)
    bot = getattr(request.app.state, "bot", None)

    # Path salah tetap 404 (tidak membocorkan path yang benar), secret salah 403.
    if path.strip("/") != expected_path or dispatcher is None or bot is None:
        logger.warning("webhook Telegram ditolak: path atau dispatcher tidak siap")
        return JSONResponse({"ok": False}, status_code=404)
    if not _secret_ok(settings, request.headers.get(SECRET_HEADER)):
        logger.warning("webhook Telegram ditolak: secret token tidak cocok")
        return JSONResponse({"ok": False}, status_code=403)

    try:
        payload = await request.json()
    except Exception:
        logger.warning("webhook Telegram ditolak: body bukan JSON")
        return JSONResponse({"ok": False}, status_code=400)

    try:
        update = Update.model_validate(payload)
    except Exception:
        # Update yang tidak dikenali tidak boleh membuat Telegram mengulang terus.
        logger.warning("webhook Telegram: update tidak valid, diabaikan")
        return JSONResponse({"ok": True})

    try:
        await dispatcher.feed_update(bot, update)
    except Exception:
        # Kesalahan di handler dicatat, tapi Telegram tetap menerima 200 agar
        # update yang sama tidak dikirim ulang berkali-kali.
        logger.exception("kesalahan saat memproses update Telegram")
    return JSONResponse({"ok": True})
