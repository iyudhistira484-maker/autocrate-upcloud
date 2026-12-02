"""Pemilihan akun UpCloud untuk percakapan bot Telegram.

Satu bot melayani beberapa akun (keputusan produk: satu bot + pemilih akun).
Pilihan disimpan per `chat_id` di tabel `bot_sessions`, bukan di FSM: FSM bisa
dibersihkan kapan saja (`/start`, `state.clear()`), sedangkan pilihan akun harus
bertahan sampai pengguna menggantinya.

Aturan yang dijaga:

1. **Akun hanya dari pilihan eksplisit.** Tanpa baris di `bot_sessions`, akun
   bawaan yang dipakai. Tidak pernah ditebak dari teks pesan.
2. **Akun nonaktif/hilang tidak dipakai.** Pilihan yang menunjuk akun nonaktif
   diabaikan dan jatuh ke akun bawaan, dengan pesan agar pengguna memilih ulang.
3. **Mode satu akun tidak berubah.** Bila `MULTI_ACCOUNT_ENABLED=false` atau
   registry tidak ada, semua helper mengembalikan service global seperti dulu.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import select

from app.db.models import BotSession
from app.db.session import Database
from app.upcloud.accounts import AccountRegistry, AccountSnapshot
from app.upcloud.service import UpCloudService

logger = logging.getLogger(__name__)

ACCOUNT_CALLBACK_PREFIX = "act:acc:"
ACCOUNT_LIST_CALLBACK = "act:accounts"


@dataclass(frozen=True)
class BotAccount:
    """Akun yang sedang dipakai sebuah percakapan bot."""

    account_id: int
    slug: str
    label: str
    service: UpCloudService
    # True bila pilihan berasal dari akun nonaktif/hilang lalu jatuh ke bawaan.
    fell_back: bool = False


@dataclass(frozen=True)
class AccountChoice:
    """Satu baris pemilih akun (tanpa token)."""

    id: int
    slug: str
    label: str
    is_default: bool
    is_active: bool


class BotAccountResolver:
    """Tentukan akun untuk satu `chat_id` dan sediakan pemilihnya."""

    def __init__(
        self,
        *,
        db: Database,
        registry: AccountRegistry | None,
        fallback_service: UpCloudService,
        multi_account: bool,
    ) -> None:
        self.db = db
        self.registry = registry
        self.fallback_service = fallback_service
        self.multi_account = bool(multi_account and registry is not None)

    # ------------------------------------------------------------------ baca
    def stored_account_id(self, chat_id: int) -> int | None:
        """Akun yang terakhir dipilih percakapan ini (None bila belum pernah)."""

        def _read() -> int | None:
            with self.db.begin() as session:
                row = session.scalars(
                    select(BotSession).where(BotSession.chat_id == int(chat_id))
                ).first()
                return int(row.account_id) if row is not None else None

        try:
            return _read()
        except Exception:  # pragma: no cover - DB rusak tidak boleh mematikan bot
            logger.exception("gagal membaca akun percakapan bot")
            return None

    def choices(self, *, only_active: bool = False) -> list[AccountChoice]:
        if not self.multi_account:
            return []
        snapshots = self.registry.store.list_snapshots(only_active=only_active)  # type: ignore[union-attr]
        return [
            AccountChoice(
                id=item.id,
                slug=item.slug,
                label=item.label or item.slug,
                is_default=item.is_default,
                is_active=item.is_active,
            )
            for item in snapshots
        ]

    def describe_current(self, chat_id: int) -> AccountChoice | None:
        """Akun yang benar-benar dipakai sekarang (setelah fallback)."""

        if not self.multi_account:
            return None
        account = self._resolve_snapshot(chat_id)
        if account is None:
            return None
        return AccountChoice(
            id=account.id,
            slug=account.slug,
            label=account.label or account.slug,
            is_default=account.is_default,
            is_active=account.is_active,
        )

    # ------------------------------------------------------------------ tulis
    def set_account(self, chat_id: int, account_id: int) -> None:
        """Simpan pilihan akun untuk percakapan ini.

        Baris `bot_sessions` mungkin belum ada (pengguna memilih akun sebelum
        memakai fitur lain), jadi dibuat dengan nilai aman untuk kolom wajib.
        """
        from app.db.models import DEFAULT_ACCOUNT_ID

        def _write() -> None:
            with self.db.begin() as session:
                row = session.scalars(
                    select(BotSession).where(BotSession.chat_id == int(chat_id))
                ).first()
                if row is None:
                    row = BotSession(
                        chat_id=int(chat_id),
                        user_id=int(chat_id),
                        account_id=int(account_id),
                        state="",
                        data_json="{}",
                    )
                    session.add(row)
                else:
                    row.account_id = int(account_id)
                session.commit()

        _write()
        # `DEFAULT_ACCOUNT_ID` diimpor agar migrasi/tipe tetap jelas di modul ini.
        _ = DEFAULT_ACCOUNT_ID

    # ------------------------------------------------------------------ inti
    async def resolve(self, chat_id: int) -> BotAccount:
        """Akun + service untuk percakapan ini.

        Selalu mengembalikan sesuatu: bila akun pilihan tidak bisa dipakai,
        akun bawaan dipakai dan `fell_back=True` supaya handler bisa memberi tahu
        pengguna.
        """
        if not self.multi_account:
            return BotAccount(
                account_id=0,
                slug="",
                label="",
                service=self.fallback_service,
            )

        account, fell_back = self._resolve_snapshot(chat_id, with_fallback_flag=True)  # type: ignore[misc]
        runtime = await asyncio.to_thread(_runtime_for, self.registry, account.id)  # type: ignore[arg-type]
        if runtime is None:
            # Akun hilang di antara pembacaan dan pembuatan runtime.
            default = self.registry.store.default()  # type: ignore[union-attr]
            if default is None:
                raise AccountUnavailable(
                    "Tidak ada akun UpCloud yang aktif. Tambahkan akun lewat dashboard."
                )
            runtime = await asyncio.to_thread(_runtime_for, self.registry, default.id)
            if runtime is None:
                raise AccountUnavailable(
                    "Akun UpCloud tidak bisa disiapkan. Periksa token akun di dashboard."
                )
            account = default
            fell_back = True
        return BotAccount(
            account_id=account.id,
            slug=account.slug,
            label=account.label or account.slug,
            service=runtime.service,
            fell_back=fell_back,
        )

    def _resolve_snapshot(
        self, chat_id: int, *, with_fallback_flag: bool = False
    ) -> AccountSnapshot | tuple[AccountSnapshot, bool] | None:
        store = self.registry.store  # type: ignore[union-attr]
        chosen = store.get(self.stored_account_id(chat_id) or 0)
        fell_back = False
        if chosen is None or not chosen.is_active:
            if chosen is not None:
                fell_back = True
            chosen = store.default()
            if chosen is None or not chosen.is_active:
                active = store.list_snapshots(only_active=True)
                chosen = active[0] if active else None
                fell_back = True
        if with_fallback_flag:
            return chosen, fell_back
        return chosen


class AccountUnavailable(Exception):
    """Tidak ada akun yang bisa dipakai bot."""


def _runtime_for(registry: AccountRegistry | None, account_id: int):
    """Sinkron: dipanggil lewat `asyncio.to_thread`."""

    if registry is None:
        return None
    return asyncio.run(registry.for_id(account_id))
