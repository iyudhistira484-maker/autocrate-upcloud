"""Perintah bantu operasional: `python -m app.core.cli <perintah>`.

Yang tersedia:

- `hash-password`  membuat hash argon2id untuk ADMIN_PASSWORD_HASH
- `gen-secret`     membuat SESSION_SECRET acak
- `check-config`   memeriksa konfigurasi tanpa membocorkan nilai rahasia
                   (`--env-file` untuk membaca berkas selain `.env`)
- `db-init`        membuat tabel SQLite (idempoten) di DATABASE_URL
- `account-add`    menambah akun UpCloud (token dibaca dari stdin, bukan argv)
- `account-list`   daftar akun + status token (tanpa mencetak token)
- `account-check`  verifikasi token akun ke API UpCloud (baca-saja)
- `account-remove` hapus akun (menolak menghapus akun terakhir)

Password tidak pernah diterima lewat argumen baris perintah (bocor di riwayat
shell dan `ps`): hanya dari prompt TTY atau stdin.
"""

from __future__ import annotations

import argparse
import getpass
import os
import secrets
import sys
from pathlib import Path

MIN_SESSION_SECRET_LENGTH = 32


def _read_password(*, confirm: bool) -> str:
    """Baca password dari TTY (tersembunyi) atau stdin bila bukan terminal."""
    if sys.stdin.isatty():
        password = getpass.getpass("Password admin: ")
        if confirm:
            again = getpass.getpass("Ulangi password: ")
            if password != again:
                raise ValueError("Password tidak sama. Coba lagi.")
    else:
        password = sys.stdin.readline().rstrip("\n")
    if len(password) < 10:
        raise ValueError("Password minimal 10 karakter.")
    if password.strip() != password:
        raise ValueError("Password tidak boleh diawali/diakhiri spasi.")
    return password


def cmd_hash_password(args: argparse.Namespace) -> int:
    from app.web.security import hash_password

    try:
        password = _read_password(confirm=not args.no_confirm)
        digest = hash_password(password)
    except ValueError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2
    # Hanya hash yang dicetak, supaya bisa langsung disalin ke .env.
    print(digest)
    print(
        "\nSalin baris di atas ke .env:  ADMIN_PASSWORD_HASH=<hash>\n"
        "Tanda $ pada berkas .env aman selama ada di dalam tanda kutip tunggal\n"
        "atau Anda memakai format ADMIN_PASSWORD_HASH='...'.",
        file=sys.stderr,
    )
    return 0


def cmd_gen_secret(args: argparse.Namespace) -> int:
    value = secrets.token_urlsafe(48)
    if len(value) < MIN_SESSION_SECRET_LENGTH:  # pragma: no cover - tidak mungkin
        print("Gagal membuat secret yang cukup panjang.", file=sys.stderr)
        return 1
    print(value)
    print(
        "\nSalin ke .env sebagai salah satu nilai acak berikut:\n"
        "  SESSION_SECRET=<nilai di atas>\n"
        "  ACCOUNTS_ENCRYPTION_KEY=<nilai di atas>   (khusus multi-akun)\n"
        "Buat nilai berbeda untuk masing-masing; jangan pakai satu nilai untuk keduanya.",
        file=sys.stderr,
    )
    return 0


def cmd_version(args: argparse.Namespace) -> int:
    """Cetak versi aplikasi (sumber: pyproject.toml)."""
    from app import __version__

    print(__version__())
    return 0


def cmd_check_config(args: argparse.Namespace) -> int:
    from app.core.config import Settings

    env_file = getattr(args, "env_file", None)
    if env_file:
        path = Path(env_file)
        if not path.is_file():
            print(f"Gagal: berkas env tidak ditemukan: {path}", file=sys.stderr)
            return 2
        # `_env_file` memakai pembaca .env milik pydantic-settings: nama variabel
        # dipetakan ke field dengan benar, `.env` di direktori kerja diabaikan,
        # dan prioritasnya tetap benar (nilai dari shell/systemd menang).
        #
        # JANGAN meneruskan isi berkas sebagai `Settings(**isi)`: keyword itu
        # harus nama field (`upcloud_api_token`), sedangkan kunci berkas berupa
        # `UPCLOUD_API_TOKEN` — salah nama akan DIABAIKAN tanpa error (extra
        # "ignore"), sehingga hasilnya terlihat "kosong" tanpa penjelasan.
        try:
            settings = Settings(_env_file=path)  # type: ignore[call-arg]
        except Exception as error:  # berkas tidak terbaca / format rusak
            print(f"Gagal membaca {env_file}: {type(error).__name__}", file=sys.stderr)
            return 2
    else:
        try:
            settings = Settings()  # type: ignore[call-arg]
        except Exception as error:  # pydantic ValidationError tanpa nilai rahasia
            print("Konfigurasi gagal dimuat:", file=sys.stderr)
            print(f"  {type(error).__name__}: {error}", file=sys.stderr)
            return 2

    problems = settings.startup_problems()

    # Nilai contoh dari .env.example mudah tertinggal apa adanya. Tanpa
    # pemeriksaan ini, `check-config` melaporkan "terisi" untuk placeholder dan
    # pengguna bingung kenapa aplikasi menolak jalan.
    def _placeholder(nilai: str) -> str:
        return "belum diisi (masih contoh)" if "ganti-dengan" in nilai.lower() else ""

    placeholder = {
        "UPCLOUD_API_TOKEN": _placeholder(settings.upcloud_token),
        "TELEGRAM_BOT_TOKEN": _placeholder(settings.telegram_bot_token.get_secret_value()),
    }
    for nama, pesan in placeholder.items():
        if pesan:
            problems.append(f"{nama} {pesan}. Isi dengan nilai asli dari UpCloud/BotFather.")

    def _status_token(nama: str, ada: bool) -> str:
        if placeholder[nama]:
            return placeholder[nama]
        return "terisi" if ada else "kosong"

    checks = [
        ("UPCLOUD_API_TOKEN", _status_token("UPCLOUD_API_TOKEN", settings.has_upcloud_token)),
        ("DRY_RUN", "true" if settings.dry_run else "false"),
        (
            "ADMIN_PASSWORD_HASH",
            "argon2id" if settings.admin_password_hash.get_secret_value().startswith("$argon2") else "belum/tidak valid",
        ),
        ("SESSION_SECRET", "cukup panjang" if len(settings.session_secret.get_secret_value()) >= MIN_SESSION_SECRET_LENGTH else "terlalu pendek"),
        ("ALLOWED_TELEGRAM_IDS", f"{len(settings.allowed_telegram_id_set)} ID" if settings.allowed_telegram_ids else "kosong"),
        ("DATABASE_URL", settings.database_url),
        ("ALLOWED_HOSTS", settings.allowed_hosts),
        ("PUBLIC_BASE_URL", settings.public_base_url),
    ]
    print("Ringkasan konfigurasi (tanpa nilai rahasia):")
    for name, value in checks:
        print(f"  {name:<22} {value}")

    if not settings.dry_run:
        print("\nPERHATIAN: DRY_RUN=false — setiap aksi akan menyentuh server UpCloud nyata.")

    if problems:
        print("\nMasalah yang harus diperbaiki:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("\nTidak ada masalah konfigurasi yang terdeteksi.")
    return 0


def cmd_db_init(args: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.db.base import engine_from_settings, init_db, sqlite_file_path

    settings = get_settings()
    url = str(settings.database_url)
    # engine_from_settings membuat folder induk berkas SQLite bila belum ada.
    engine = engine_from_settings(settings)
    try:
        init_db(engine)
    finally:
        engine.dispose()
    location = sqlite_file_path(url)
    print(f"Tabel siap di {location if location else url}")
    return 0


def _open_account_store():
    """Siapkan Database + AccountStore dari Settings (tanpa menampilkan rahasia)."""
    from app.core.config import get_settings
    from app.core.crypto import TokenCipher, TokenCipherError
    from app.db.base import create_session_factory, engine_from_settings, init_db
    from app.db.session import Database
    from app.upcloud.accounts import AccountStore

    settings = get_settings()
    key = settings.accounts_encryption_key.get_secret_value()
    if not key.strip():
        raise TokenCipherError(
            "ACCOUNTS_ENCRYPTION_KEY kosong. Buat dengan: python -m app.core.cli gen-secret"
        )
    engine = engine_from_settings(settings)
    init_db(engine)
    store = AccountStore(Database(create_session_factory(engine)), TokenCipher.from_key(key))
    return engine, store, settings


def _read_token_from_stdin(prompt: str) -> str:
    """Token tidak pernah diterima lewat argv (bocor di riwayat shell & `ps`)."""
    if sys.stdin.isatty():
        return getpass.getpass(prompt).strip()
    return sys.stdin.readline().strip()


def cmd_account_add(args: argparse.Namespace) -> int:
    from app.core.crypto import TokenCipherError
    from app.upcloud.accounts import AccountError

    try:
        engine, store, _ = _open_account_store()
    except TokenCipherError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2
    if getattr(args, "from_env", False):
        # Dipakai saat upgrade: pindahkan akun dari .env ke database tanpa
        # mengetik ulang token (dan tanpa menaruhnya di riwayat shell).
        token = os.environ.get("UPCLOUD_API_TOKEN", "").strip()
        if not token:
            print("Gagal: UPCLOUD_API_TOKEN di lingkungan kosong.", file=sys.stderr)
            engine.dispose()
            return 2
    else:
        token = _read_token_from_stdin("Token API UpCloud: ")
    try:
        account = store.create(
            slug=args.slug,
            label=args.label or args.slug,
            token=token,
            is_default=args.default,
            dry_run=not args.live,
            max_servers=args.max_servers,
            max_monthly_cost=args.max_monthly_cost,
            min_credits_required=args.min_credits,
        )
    except (AccountError, TokenCipherError) as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    print(f"Akun '{account.slug}' ditambahkan (id={account.id}, token {account.token_hint}).")
    print(f"Mode: {'DRY_RUN' if account.dry_run else 'NYATA (hati-hati)'}")
    return 0


def cmd_account_list(args: argparse.Namespace) -> int:
    from app.core.crypto import TokenCipherError

    try:
        engine, store, _ = _open_account_store()
    except TokenCipherError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2
    try:
        accounts = store.list_snapshots()
    finally:
        engine.dispose()
    if not accounts:
        print("Belum ada akun. Tambahkan dengan: python -m app.core.cli account-add")
        return 0
    print(f"{'ID':<3} {'SLUG':<14} {'LABEL':<20} {'TOKEN':<10} {'MODE':<8} {'STATUS':<10} USERNAME")
    for account in accounts:
        status = "aktif" if account.is_active else "nonaktif"
        if account.is_default:
            status += "*"
        mode = "DRY_RUN" if account.dry_run else "NYATA"
        print(
            f"{account.id:<3} {account.slug:<14} {account.label[:19]:<20} "
            f"{account.token_hint or '-':<10} {mode:<8} {status:<10} {account.username or '-'}"
        )
    return 0


def cmd_account_check(args: argparse.Namespace) -> int:
    """Panggil `/account` untuk akun tertentu — bukti token masih berlaku."""
    import asyncio

    from app.core.crypto import TokenCipherError
    from app.upcloud.accounts import AccountError
    from app.upcloud.client import UpCloudClient
    from app.upcloud.service import UpCloudService

    try:
        engine, store, settings = _open_account_store()
    except TokenCipherError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2

    account = store.get_by_slug(args.slug) if not args.slug.isdigit() else store.get(int(args.slug))
    if account is None:
        print(f"Akun '{args.slug}' tidak ditemukan.", file=sys.stderr)
        engine.dispose()
        return 2

    async def _run() -> int:
        try:
            token = store.token_for(account.id)
        except AccountError as error:
            print(f"Gagal: {error}", file=sys.stderr)
            return 2
        account_settings = settings.model_copy(
            update={"upcloud_api_token": type(settings.upcloud_api_token)(token)}
        )
        async with UpCloudClient(account_settings) as client:
            service = UpCloudService(account_settings, client)
            try:
                info = await service.get_account(refresh=True)
            except Exception as error:  # AppError / jaringan
                message = getattr(error, "message", type(error).__name__)
                store.record_check(account.id, ok=False, message=message)
                print(f"GAGAL {account.slug}: {message}", file=sys.stderr)
                return 1
        store.record_check(account.id, ok=True, message="Token valid.", username=info.username)
        print(f"OK {account.slug}: username={info.username}")
        limits = info.resource_limits
        print(
            "  batas resource: "
            f"{limits.get('cores', '-')} core / {limits.get('memory', '-')} MiB / "
            f"{limits.get('storage_total', '-')} GB"
        )
        return 0

    try:
        return asyncio.run(_run())
    finally:
        engine.dispose()


def cmd_account_remove(args: argparse.Namespace) -> int:
    from app.core.crypto import TokenCipherError
    from app.upcloud.accounts import AccountError

    try:
        engine, store, _ = _open_account_store()
    except TokenCipherError as error:
        print(f"Gagal: {error}", file=sys.stderr)
        return 2
    account = store.get_by_slug(args.slug) if not args.slug.isdigit() else store.get(int(args.slug))
    if account is None:
        print(f"Akun '{args.slug}' tidak ditemukan.", file=sys.stderr)
        engine.dispose()
        return 2
    try:
        store.delete(account.id, force=bool(getattr(args, "force", False)))
    except AccountError as error:
        print(f"Gagal: {error.message}", file=sys.stderr)
        if error.code == "account_has_servers":
            print(
                "Bila VPS itu sudah Anda hapus manual di hub UpCloud, ulangi dengan --force.",
                file=sys.stderr,
            )
        return 2
    finally:
        engine.dispose()
    print(f"Akun '{account.slug}' dihapus. Token UpCloud tidak ikut dicabut — "
          "cabut manual di Hub bila tidak dipakai lagi.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.core.cli",
        description="Perintah bantu autocrate-upcloud.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    hash_parser = sub.add_parser("hash-password", help="buat hash argon2id untuk ADMIN_PASSWORD_HASH")
    hash_parser.add_argument(
        "--no-confirm",
        action="store_true",
        help="jangan minta pengulangan (berguna untuk input dari stdin)",
    )
    hash_parser.set_defaults(func=cmd_hash_password)

    secret_parser = sub.add_parser("gen-secret", help="buat SESSION_SECRET acak")
    secret_parser.set_defaults(func=cmd_gen_secret)

    version_parser = sub.add_parser("version", help="cetak versi aplikasi")
    version_parser.set_defaults(func=cmd_version)

    check_parser = sub.add_parser("check-config", help="periksa konfigurasi tanpa membocorkan rahasia")
    check_parser.add_argument(
        "--env-file",
        metavar="BERKAS",
        help="baca konfigurasi dari berkas ini (mis. /etc/autocrate/autocrate.env)",
    )
    check_parser.set_defaults(func=cmd_check_config)

    db_parser = sub.add_parser("db-init", help="buat tabel database (idempoten)")
    db_parser.set_defaults(func=cmd_db_init)

    add_parser = sub.add_parser("account-add", help="tambah akun UpCloud (token lewat stdin)")
    add_parser.add_argument("--slug", required=True, help="nama pendek untuk URL, mis. produksi")
    add_parser.add_argument("--label", default="", help="nama tampil (default: slug)")
    add_parser.add_argument("--default", action="store_true", help="jadikan akun default")
    add_parser.add_argument(
        "--live", action="store_true", help="akun ini boleh melakukan aksi nyata (DRY_RUN=false)"
    )
    add_parser.add_argument(
        "--from-env",
        action="store_true",
        help="ambil token dari UPCLOUD_API_TOKEN (untuk memindahkan akun .env)",
    )
    add_parser.add_argument("--max-servers", type=int, default=None, help="batas VPS akun ini")
    add_parser.add_argument(
        "--min-credits", type=float, default=None, help="ambang saldo minimum akun ini (USD)"
    )
    add_parser.add_argument(
        "--max-monthly-cost", type=float, default=None, help="batas biaya bulanan akun ini (USD)"
    )
    add_parser.set_defaults(func=cmd_account_add)

    list_parser = sub.add_parser("account-list", help="daftar akun UpCloud")
    list_parser.set_defaults(func=cmd_account_list)

    check_parser_acc = sub.add_parser("account-check", help="verifikasi token akun (baca-saja)")
    check_parser_acc.add_argument("slug", help="slug atau id akun")
    check_parser_acc.set_defaults(func=cmd_account_check)

    remove_parser = sub.add_parser("account-remove", help="hapus akun (bukan akun terakhir)")
    remove_parser.add_argument("slug", help="slug atau id akun")
    remove_parser.add_argument(
        "--force",
        action="store_true",
        help="hapus walau masih ada VPS tercatat (hanya bila VPS sudah dihapus manual)",
    )
    remove_parser.set_defaults(func=cmd_account_remove)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover - dijalankan manual
    sys.exit(main())
