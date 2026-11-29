# autocrate-upcloud

Membuat dan mengelola Cloud Server UpCloud dari **bot Telegram** dan
**web dashboard**, memakai satu service layer yang sama.

> Status: **Tahap 4 dari 6 selesai** — arsitektur, client UpCloud + service
> layer, dan **bot Telegram lengkap** (buat, daftar, detail, start/stop/restart,
> hapus, saldo, preset, log aktivitas). 229 test tanpa jaringan (57 di antaranya
> alur bot end-to-end lewat `Dispatcher.feed_update`), plus **kontrak desain**
> (token warna dengan kontras terverifikasi, 29 komponen, sketsa layout
> 360/768/1440px). Web dashboard menyusul.

## Dokumen

| Berkas | Isi |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | prinsip, struktur folder, lapisan, model data, keamanan, rencana uji |
| [`docs/UPCLOUD-API.md`](docs/UPCLOUD-API.md) | endpoint & field yang dipakai, catatan `VERIFIKASI` |
| [`docs/STAGE-2.md`](docs/STAGE-2.md) | hasil Tahap 2: modul, keputusan, bug yang diperbaiki, batas pengujian |
| [`docs/STAGE-3.md`](docs/STAGE-3.md) | hasil Tahap 3: perintah bot, alur, keputusan, bug, cara verifikasi |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Tahap 4: design token, kontras terukur, komponen, sketsa layout, aturan aksesibilitas |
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

## Bot Telegram

```bash
python -m app.bot.main          # long polling, butuh TELEGRAM_BOT_TOKEN + ALLOWED_TELEGRAM_IDS
```

| Perintah | Isi |
|---|---|
| `/start` | menu utama |
| `/create` | wizard zone → plan → OS → storage → hostname → SSH → ringkasan → konfirmasi |
| `/list` | daftar VPS dengan paginasi, detail, start/stop/restart, hapus |
| `/balance` | saldo kredit dan batas resource |
| `/presets` | buat cepat dari preset (konfirmasi tetap diminta) |
| `/help` | ringkasan perintah |

Hanya ID di `ALLOWED_TELEGRAM_IDS` yang dilayani. Pembuatan menunggu status
`started`, lalu mengirim IP + cara login. Hapus selalu dua langkah: tombol, lalu
mengetik hostname persis.

## Tahapan

1. Arsitektur, struktur folder, `.env.example` — **selesai**
2. Client UpCloud + unit test dengan mock — **selesai** (`docs/STAGE-2.md`)
3. Bot Telegram — **selesai** (`docs/STAGE-3.md`)
4. Design token, daftar komponen, sketsa layout — **selesai** (`docs/DESIGN.md`)
5. Web dashboard
6. Docker, README instalasi Ubuntu, troubleshooting

Setiap tahap berhenti untuk ditinjau sebelum lanjut.
