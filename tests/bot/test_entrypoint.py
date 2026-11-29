"""Entrypoint `python -m app.bot.main` menolak konfigurasi tidak lengkap tanpa crash."""

from __future__ import annotations

from app.bot import main as bot_main
from app.core.config import Settings


def _settings(**overrides) -> Settings:
    base = {
        "_env_file": None,
        "session_secret": "x" * 40,
        "admin_password_hash": "$argon2id$v=19$m=65536,t=3,p=4$abc$def",
    }
    base.update(overrides)
    return Settings(**base)


async def test_tanpa_token_bot_keluar_dengan_kode_2(monkeypatch) -> None:
    settings = _settings(telegram_bot_token="")
    monkeypatch.setattr(bot_main, "build_bot", lambda *_: None)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    assert await bot_main._amain() == 2


async def test_session_secret_pendek_ditolak(monkeypatch) -> None:
    settings = _settings(telegram_bot_token="42:TESTTOKEN", session_secret="pendek")
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    assert await bot_main._amain() == 2


async def test_konfigurasi_lengkap_lanjut_ke_polling(monkeypatch, tmp_path) -> None:
    settings = _settings(
        telegram_bot_token="42:TESTTOKEN",
        allowed_telegram_ids="111",
        database_url=f"sqlite+pysqlite:///{tmp_path / 'bot.db'}",
    )
    called: dict[str, object] = {}

    async def fake_run_polling(settings_arg, service_arg, db_arg) -> None:  # noqa: ANN001
        called["dry_run"] = settings_arg.dry_run
        with db_arg.begin() as session:  # skema sudah dibuat oleh init_db
            session.execute(__import__("sqlalchemy").text("SELECT count(*) FROM activity_logs"))

    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(bot_main, "run_polling", fake_run_polling)

    assert await bot_main._amain() == 0
    assert called["dry_run"] is True
