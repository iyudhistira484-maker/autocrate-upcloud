"""Perintah bantu operasional: `python -m app.core.cli <perintah>`.

Yang tersedia:

- `hash-password`  membuat hash argon2id untuk ADMIN_PASSWORD_HASH
- `gen-secret`     membuat SESSION_SECRET acak
- `check-config`   memeriksa konfigurasi tanpa membocorkan nilai rahasia
                   (`--env-file` untuk membaca berkas selain `.env`)
- `db-init`        membuat tabel SQLite (idempoten) di DATABASE_URL

Password tidak pernah diterima lewat argumen baris perintah (bocor di riwayat
shell dan `ps`): hanya dari prompt TTY atau stdin.
"""

from __future__ import annotations

import argparse
import getpass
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
    print("\nSalin ke .env:  SESSION_SECRET=<nilai di atas>", file=sys.stderr)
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
    checks = [
        ("UPCLOUD_API_TOKEN", "terisi" if settings.has_upcloud_token else "kosong"),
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

    check_parser = sub.add_parser("check-config", help="periksa konfigurasi tanpa membocorkan rahasia")
    check_parser.add_argument(
        "--env-file",
        metavar="BERKAS",
        help="baca konfigurasi dari berkas ini (mis. /etc/autocrate/autocrate.env)",
    )
    check_parser.set_defaults(func=cmd_check_config)

    db_parser = sub.add_parser("db-init", help="buat tabel database (idempoten)")
    db_parser.set_defaults(func=cmd_db_init)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover - dijalankan manual
    sys.exit(main())
