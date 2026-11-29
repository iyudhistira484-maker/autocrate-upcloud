# autocrate-upcloud

Membuat dan mengelola Cloud Server UpCloud dari **bot Telegram** dan
**web dashboard**, memakai satu service layer yang sama.

> Status: **Tahap 1 dari 6 selesai** — arsitektur, struktur folder, `.env.example`,
> dan kontrak API terverifikasi. Kode aplikasi diisi pada tahap berikutnya.

## Dokumen

| Berkas | Isi |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | prinsip, struktur folder, lapisan, model data, keamanan, rencana uji |
| [`docs/UPCLOUD-API.md`](docs/UPCLOUD-API.md) | endpoint & field yang dipakai, catatan `VERIFIKASI` |
| [`.env.example`](.env.example) | seluruh konfigurasi yang dibaca aplikasi |

## Ringkasan stack

Python 3.12 · FastAPI · aiogram 3 · httpx (async) · SQLAlchemy + SQLite ·
Jinja2 + HTMX + CSS bertoken sendiri · Docker Compose.

## Mulai cepat (setelah Tahap 6)

```bash
cp .env.example .env          # isi UPCLOUD_API_TOKEN, TELEGRAM_BOT_TOKEN, ALLOWED_TELEGRAM_IDS
python -m app.core.cli hash-password   # salin hash ke ADMIN_PASSWORD_HASH
docker compose up -d --build
```

Biarkan `DRY_RUN=true` sampai semua alur (buat, start/stop, hapus) dicoba tanpa
menyentuh server nyata.

## Tahapan

1. Arsitektur, struktur folder, `.env.example` — **selesai**
2. Client UpCloud + unit test dengan mock
3. Bot Telegram
4. Design token, daftar komponen, sketsa layout
5. Web dashboard
6. Docker, README instalasi Ubuntu, troubleshooting

Setiap tahap berhenti untuk ditinjau sebelum lanjut.
