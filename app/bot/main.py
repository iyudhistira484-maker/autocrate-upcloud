"""Perakitan bot Telegram.

- `build_bot` / `build_dispatcher` dipakai oleh `app/main.py` (webhook) maupun
  `run_polling` (mode polling untuk development).
- Semua handler berada di balik `AllowedUsersMiddleware`: user di luar
  ALLOWED_TELEGRAM_IDS tidak pernah mencapai logika bisnis.
"""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.handlers import balance, common, create, presets, servers
from app.bot.middleware import AllowedUsersMiddleware, DependenciesMiddleware
from app.core.config import Settings
from app.db.session import Database
from app.upcloud.service import UpCloudService

logger = logging.getLogger(__name__)


def build_bot(settings: Settings) -> Bot:
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN kosong")
    return Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )


def build_dispatcher(settings: Settings, service: UpCloudService, db: Database, *, storage=None) -> Dispatcher:
    dispatcher = Dispatcher(storage=storage or MemoryStorage())

    # Middleware global: dependensi dulu, lalu allowlist.
    dispatcher.message.middleware(DependenciesMiddleware(service, db))
    dispatcher.callback_query.middleware(DependenciesMiddleware(service, db))
    allowed = AllowedUsersMiddleware(settings.allowed_telegram_id_set)
    dispatcher.message.middleware(allowed)
    dispatcher.callback_query.middleware(allowed)

    # Urutan router penting: alur yang punya state lebih dulu, lalu common.
    # Router modul bersifat singleton; `_attach` melepas parent lama agar
    # dispatcher baru (mis. di test) bisa memakai router yang sama.
    for router in (create.router, servers.router, presets.router, balance.router, common.router):
        router._parent_router = None  # noqa: SLF001 - aiogram tidak menyediakan API detach
        dispatcher.include_router(router)
    return dispatcher


async def run_polling(settings: Settings, service: UpCloudService, db: Database) -> None:
    """Jalankan bot dengan long polling (development)."""
    if settings.telegram_use_webhook:
        raise RuntimeError("run_polling dipanggil saat TELEGRAM_USE_WEBHOOK=true")
    bot = build_bot(settings)
    dispatcher = build_dispatcher(settings, service, db)
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("bot Telegram berjalan (polling)")
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()


async def _amain() -> int:
    """Entrypoint `python -m app.bot.main`: bot saja, tanpa web."""
    from pathlib import Path

    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.db.base import create_db_engine, create_session_factory, init_db
    from app.db.session import Database
    from app.upcloud.client import UpCloudClient

    settings = get_settings()
    setup_logging(settings.log_level, settings.secrets_for_redaction())

    # `startup_problems()` sudah mencakup token bot, secret, dan session secret.
    problems = settings.startup_problems()
    for problem in problems:
        logger.error("konfigurasi: %s", problem)
    if problems:
        return 2

    if settings.database_url.startswith("sqlite+pysqlite:////"):
        Path(settings.database_url.rsplit("////", 1)[1]).parent.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    database = Database(create_session_factory(engine))

    logger.info("DRY_RUN=%s", settings.dry_run)
    client = UpCloudClient(settings)
    service = UpCloudService(settings, client)
    try:
        await run_polling(settings, service, database)
    except (KeyboardInterrupt, SystemExit):
        logger.info("bot dihentikan")
    finally:
        await client.aclose()
        engine.dispose()
    return 0


if __name__ == "__main__":  # pragma: no cover - dijalankan manual
    import asyncio
    import sys

    sys.exit(asyncio.run(_amain()))
