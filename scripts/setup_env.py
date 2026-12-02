"""Siapkan `.env` untuk pemasangan baru, dengan aman dan bisa diulang.

Kenapa ada: langkah paling rawan salah ketik saat memasang bukan Docker, tapi
mengisi `.env` — terutama `ADMIN_PASSWORD_HASH` yang mengandung `$` (rusak bila
tidak dikutip) dan `ACCOUNTS_ENCRYPTION_KEY` yang harus berbeda dari
`SESSION_SECRET`. Skrip ini mengisi bagian yang bisa dibuat otomatis, meminta
yang harus dari pengguna, lalu memeriksa hasilnya.

    python -m scripts.setup_env --domain panel.contoh.com
    python -m scripts.setup_env --domain http://1.2.3.4:8000 --no-multi-account

Sifatnya:
- **tidak pernah menimpa** `.env` yang sudah ada (pakai `--force` bila memang mau)
- rahasia dibuat acak di sini, sandi admin diminta lewat prompt tersembunyi
- nilai rahasia **tidak pernah dicetak** ke layar
- diakhiri `check-config` supaya salah isi ketahuan sebelum `docker compose up`
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import secrets
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _prompt_sandi() -> str:
    """Minta sandi admin dua kali, tersembunyi. Bisa lewat stdin (non-TTY)."""
    import getpass

    if sys.stdin.isatty():
        pertama = getpass.getpass("Sandi admin dashboard: ")
        kedua = getpass.getpass("Ulangi sandi: ")
    else:  # piped: satu baris
        pertama = sys.stdin.readline().strip()
        kedua = pertama
    if not pertama:
        raise SystemExit("Sandi tidak boleh kosong.")
    if pertama != kedua:
        raise SystemExit("Sandi tidak sama. Ulangi.")
    if len(pertama) < 12:
        raise SystemExit("Sandi minimal 12 karakter.")
    return pertama


def _hash_sandi(sandi: str) -> str:
    sys.path.insert(0, str(ROOT))
    from app.web.security import hash_password

    return hash_password(sandi)


def _ganti(isi: str, kunci: str, nilai: str) -> str:
    """Ganti satu baris `KUNCI=...` tanpa merusak baris lain.

    Sengaja regex ber-anchor `^`, bukan `str.replace("KUNCI=", ...)`: pola itu
    pernah menghasilkan `DATABASE_URL=<nilai>sqlite+pysqlite:////data/...`.
    """
    pola = re.compile(rf"^{re.escape(kunci)}=.*$", re.M)
    if not pola.search(isi):
        raise SystemExit(f"Kunci {kunci} tidak ditemukan di .env.example")
    return pola.sub(lambda _: f"{kunci}={nilai}", isi, count=1)


def siapkan(*, domain: str, multi_akun: bool, sandi_hash: str,
            telegram_token: str = "", telegram_ids: str = "") -> str:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    session_secret = secrets.token_urlsafe(48)
    kunci_akun = secrets.token_urlsafe(48)
    while kunci_akun == session_secret:  # praktis mustahil, tapi murah
        kunci_akun = secrets.token_urlsafe(48)

    isi = template
    isi = _ganti(isi, "SESSION_SECRET", session_secret)
    # Hash mengandung `$`: wajib dikutip tunggal agar tidak dianggap variabel.
    isi = _ganti(isi, "ADMIN_PASSWORD_HASH", f"'{sandi_hash}'")
    isi = _ganti(isi, "MULTI_ACCOUNT_ENABLED", "true" if multi_akun else "false")
    if multi_akun:
        isi = _ganti(isi, "ACCOUNTS_ENCRYPTION_KEY", kunci_akun)
    # Mode awal selalu dry-run: pratinjau dulu, baru buat VPS sungguhan.
    isi = _ganti(isi, "DRY_RUN", "true")

    host = re.sub(r"^https?://", "", domain).split("/")[0].split(":")[0]
    pakai_https = domain.startswith("https://") or "://" not in domain
    isi = _ganti(isi, "PUBLIC_BASE_URL", domain if "://" in domain else f"https://{domain}")
    isi = _ganti(isi, "ALLOWED_HOSTS", f"{host},localhost,127.0.0.1")
    # Akses http (IP:8000 / uji lokal): cookie Secure WAJIB dimatikan, kalau
    # tidak browser membuang cookie sesi dan login gagal 403 "sesi kedaluwarsa".
    if not pakai_https:
        isi = _ganti(isi, "SESSION_COOKIE_SECURE", "false")
        if re.search(r"^ALLOW_INSECURE_HTTP=", isi, re.M):
            isi = _ganti(isi, "ALLOW_INSECURE_HTTP", "true")
        else:
            isi = isi.rstrip() + "\n# Akses tanpa TLS: matikan HSTS agar browser tidak dipaksa https.\nALLOW_INSECURE_HTTP=true\n"
    if telegram_token:
        isi = _ganti(isi, "TELEGRAM_BOT_TOKEN", telegram_token)
    if telegram_ids:
        isi = _ganti(isi, "ALLOWED_TELEGRAM_IDS", telegram_ids)
    return isi


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Siapkan .env untuk pemasangan baru")
    parser.add_argument("--domain", required=True,
                        help="panel.contoh.com atau http://IP:8000 (dipakai bot webhook & ALLOWED_HOSTS)")
    parser.add_argument("--no-multi-account", action="store_true",
                        help="matikan multi-akun (mode satu akun seperti 1.0.0)")
    parser.add_argument("--telegram-token", default="", help="token bot; kosong = isi nanti")
    parser.add_argument("--telegram-ids", default="", help="id Telegram yang boleh memakai bot (pisah koma)")
    parser.add_argument("--force", action="store_true", help="timpa .env yang sudah ada")
    parser.add_argument("--env-path", type=pathlib.Path, default=ROOT / ".env")
    args = parser.parse_args(argv)

    if args.env_path.exists() and not args.force:
        print(f"{args.env_path} sudah ada — tidak ditimpa. Pakai --force bila memang mau.", file=sys.stderr)
        return 2

    sandi = _prompt_sandi()
    isi = siapkan(
        domain=args.domain,
        multi_akun=not args.no_multi_account,
        sandi_hash=_hash_sandi(sandi),
        telegram_token=args.telegram_token,
        telegram_ids=args.telegram_ids,
    )
    args.env_path.write_text(isi, encoding="utf-8")
    os.chmod(args.env_path, 0o600)  # hanya pemilik yang boleh membaca
    print(f".env dibuat: {args.env_path} (mode 600)")
    print("  SESSION_SECRET, ADMIN_PASSWORD_HASH, ALLOWED_HOSTS: terisi")
    print(f"  MULTI_ACCOUNT_ENABLED: {'true' if not args.no_multi_account else 'false'}")
    print("  DRY_RUN: true (sengaja — coba dulu tanpa membuat VPS sungguhan)")

    sisa = []
    if "ganti-dengan-token-upcloud" in isi:
        sisa.append("UPCLOUD_API_TOKEN (hub.upcloud.com → API tokens)")
    if "ganti-dengan-token-bot" in isi:
        sisa.append("TELEGRAM_BOT_TOKEN (@BotFather)")
    if re.search(r"^ALLOWED_TELEGRAM_IDS=123456789$", isi, re.M):
        sisa.append("ALLOWED_TELEGRAM_IDS (id Telegram Anda)")
    if sisa:
        print("\nMasih perlu Anda isi sendiri:")
        for item in sisa:
            print(f"  - {item}")

    print("\nMemeriksa konfigurasi…")
    hasil = subprocess.run(
        [sys.executable, "-m", "app.core.cli", "check-config", "--env-file", str(args.env_path)],
        cwd=str(ROOT), text=True, capture_output=True,
    )
    print(hasil.stdout.rstrip() or hasil.stderr.rstrip())
    return 0 if hasil.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
