"""Prosedur pemulihan di `docs/PEMULIHAN.md` diuji, bukan hanya ditulis.

Yang dijaga:
1. `sqlite3 .backup()` menghasilkan database utuh (dasar semua cadangan),
2. token akun tetap bisa dibaca setelah restore (kunci enkripsi sama),
3. kunci yang salah ditolak dengan pesan yang jelas, bukan crash,
4. `db-init` idempoten pada hasil restore.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.crypto import TokenCipher, TokenCipherError
from app.db.base import create_db_engine, create_session_factory, init_db
from app.db.models import UpCloudAccount
from app.db.session import Database
from app.upcloud.accounts import AccountStore

KEY = "kunci-pemulihan-uji-0123456789abcdefghij"


@pytest.fixture
def database(tmp_path: Path) -> Database:
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'live.db'}")
    init_db(engine)
    return Database(create_session_factory(engine))


@pytest.fixture
def terisi(database: Database):
    store = AccountStore(database, TokenCipher.from_key(KEY))
    store.create(slug="produksi", label="Produksi", token="ucat_rahasia_1234", is_default=True)
    return database


def _backup(asal: Path, tujuan: Path) -> None:
    src = sqlite3.connect(asal)
    dst = sqlite3.connect(tujuan)
    try:
        src.backup(dst)  # sama dengan `sqlite3 .backup` / langkah 2a
    finally:
        dst.close()
        src.close()


def test_backup_sqlite_menghasilkan_salinan_utuh(terisi: Database, tmp_path: Path) -> None:
    asal = tmp_path / "live.db"
    cadangan = tmp_path / "backup.db"
    _backup(asal, cadangan)

    cek = sqlite3.connect(cadangan)
    try:
        assert cek.execute("pragma integrity_check").fetchone()[0] == "ok"
        assert cek.execute("select count(*) from upcloud_accounts").fetchone()[0] == 1
    finally:
        cek.close()


def test_restore_mempertahankan_token_yang_bisa_didekripsi(terisi: Database, tmp_path: Path) -> None:
    """Langkah 2a: cadangan disalin kembali, lalu `db-init`, lalu token dibaca."""
    cadangan = tmp_path / "backup.db"
    _backup(tmp_path / "live.db", cadangan)

    # Rusakkan database berjalan, lalu pulihkan seperti runbook.
    (tmp_path / "live.db").write_bytes(b"rusak")
    (tmp_path / "rusak.db").write_bytes(b"rusak")
    (tmp_path / "live.db").write_bytes(cadangan.read_bytes())

    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'live.db'}")
    init_db(engine)  # langkah 5: idempoten, tidak menghapus data
    db = Database(create_session_factory(engine))
    store = AccountStore(db, TokenCipher.from_key(KEY))

    akun = store.get_by_slug("produksi")
    assert akun is not None
    with db.begin() as session:
        baris = session.query(UpCloudAccount).filter_by(slug="produksi").one()
        # Kunci yang sama harus bisa membuka token hasil restore.
        assert TokenCipher.from_key(KEY).decrypt(baris.token_encrypted) == "ucat_rahasia_1234"


def test_kunci_salah_ditolak_dengan_pesan_jelas(terisi: Database) -> None:
    """Runbook bagian 4: pesan harus menyebut ACCOUNTS_ENCRYPTION_KEY."""
    with terisi.begin() as session:
        terenkripsi = session.query(UpCloudAccount).one().token_encrypted

    cipher_salah = TokenCipher.from_key("kunci-yang-berbeda-sama-sekali-0123456789")
    with pytest.raises(TokenCipherError) as info:
        cipher_salah.decrypt(terenkripsi)
    assert "ACCOUNTS_ENCRYPTION_KEY berbeda" in str(info.value)


def test_db_init_idempoten_pada_hasil_restore(terisi: Database, tmp_path: Path) -> None:
    cadangan = tmp_path / "backup.db"
    _backup(tmp_path / "live.db", cadangan)
    (tmp_path / "live.db").write_bytes(cadangan.read_bytes())

    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'live.db'}")
    for _ in range(3):
        init_db(engine)
    db = Database(create_session_factory(engine))
    with db.begin() as session:
        assert session.query(UpCloudAccount).count() == 1
