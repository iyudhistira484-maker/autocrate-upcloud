"""Konfigurasi logging dan penyensuran rahasia.

Filter ini menjadi jaring pengaman terakhir: meskipun ada kode yang keliru
melog header Authorization atau token, nilainya diganti sebelum ditulis.
"""

from __future__ import annotations

import logging
import re
import sys

REDACTED = "[REDACTED]"

_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Authorization: Bearer xxx / Basic xxx
    re.compile(r"(?i)(authorization\s*[:=]\s*)(bearer|basic)\s+[A-Za-z0-9._~+/=-]+"),
    # Token API UpCloud (format saat ini: ucat_...)
    re.compile(r"\bucat_[A-Za-z0-9]{10,}\b"),
    # Token bot Telegram: angka diikuti titik dua lalu string panjang
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b"),
    # kunci=value untuk nama yang sensitif
    re.compile(r"(?i)\b(upcloud_api_token|telegram_bot_token|session_secret|admin_password_hash|"
               r"telegram_webhook_secret|password|api_token)\b(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
)


class SecretRedactionFilter(logging.Filter):
    """Sensor rahasia pada pesan log, argumen format, dan traceback."""

    def __init__(self, secrets: list[str] | None = None) -> None:
        super().__init__()
        self._secrets = sorted({s for s in (secrets or []) if s and len(s) >= 6}, key=len, reverse=True)

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, REDACTED)
        for pattern in _PATTERNS:
            if pattern.groups >= 3:
                text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
            elif pattern.groups == 2:
                text = pattern.sub(lambda m: f"{m.group(1)}{REDACTED}", text)
            else:
                text = pattern.sub(REDACTED, text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - pesan rusak tidak boleh mematikan logging
            message = str(record.msg)
        record.msg = self._scrub(message)
        record.args = ()
        if record.exc_info and record.exc_info[1] is not None:
            record.exc_text = self._scrub(
                logging.Formatter().formatException(record.exc_info)
            )
            record.exc_info = None
        return True


def setup_logging(level: str = "INFO", secrets: list[str] | None = None) -> None:
    """Konfigurasi logging root sekali saja, dengan filter rahasia."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)-7s %(name)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    handler.addFilter(SecretRedactionFilter(secrets))
    root.addHandler(handler)
    root.setLevel(level.upper())

    # httpx mencatat URL lengkap pada level INFO; cukup WARNING di produksi.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
