# autocrate-upcloud

Membuat dan mengelola Cloud Server UpCloud dari **bot Telegram** dan
**web dashboard**, memakai satu service layer yang sama.

> Status: **Tahap 5 dari 6 selesai** — arsitektur, client UpCloud + service
> layer, **bot Telegram lengkap**, kontrak desain, dan **dashboard web** (daftar,
> buat, detail, aksi daya, hapus, preset, log, pengaturan). 333 test tanpa
> jaringan (101 di antaranya dashboard web, 60 alur bot end-to-end), `ruff`
> bersih. Sisa Tahap 6: Docker Compose, instalasi Ubuntu, troubleshooting.

## Dokumen

| Berkas | Isi |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | prinsip, struktur folder, lapisan, model data, keamanan, rencana uji |
| [`docs/UPCLOUD-API.md`](docs/UPCLOUD-API.md) | endpoint & field yang dipakai, catatan `VERIFIKASI` |
| [`docs/STAGE-2.md`](docs/STAGE-2.md) | hasil Tahap 2: modul, keputusan, bug yang diperbaiki, batas pengujian |
| [`docs/STAGE-3.md`](docs/STAGE-3.md) | hasil Tahap 3: perintah bot, alur, keputusan, bug, cara verifikasi |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Tahap 4: design token, kontras terukur, komponen, sketsa layout, aturan aksesibilitas |
| [`docs/STAGE-5.md`](docs/STAGE-5.md) | hasil Tahap 5: rute dashboard, keputusan, keamanan, verifikasi, batasan |
| [`.env.example`](.env.example) | seluruh konfigurasi yang dibaca aplikasi |

## Ringkasan stack

Python 3.12 · FastAPI · aiogram 3 · httpx (async) · SQLAlchemy + SQLite ·
Jinja2 + CSS bertoken sendiri (tanpa build step) + JS ~240 baris · Docker Compose.

## Mulai cepat (setelah Tahap 6)

```bash
cp .env.example .env          # isi UPCLOUD_API_TOKEN, TELEGRAM_BOT_TOKEN, ALLOWED_TELEGRAM_IDS
python -m app.core.cli hash-password   # salin hash ke ADMIN_PASSWORD_HASH
docker compose up -d --build
```

Biarkan `DRY_RUN=true` sampai semua alur (buat, start/stop, hapus) dicoba tanpa
menyentuh server nyata.

## Web dashboard

```bash
python -m app.web.app          # setara: uvicorn app.web.app:create_app --factory --port 8000
```

Buka `http://localhost:8000`, masuk dengan `ADMIN_USERNAME` dan password yang
hash-nya ada di `ADMIN_PASSWORD_HASH`.

| Halaman | Isi |
|---|---|
| **Server** (`/`) | tabel VPS: nama, status, IP, zone, plan, biaya, aksi; cari, filter status, sortir, paginasi |
| **Buat** (`/servers/new`) | satu halaman: zone → plan → OS → storage → hostname → SSH/password, ringkasan biaya selalu terlihat |
| **Progres** (`/servers/jobs/{key}`) | tahap nyata (precheck → POST → menunggu `started`), lalu IP + cara login |
| **Detail** (`/servers/{uuid}`) | IP/UUID dengan tombol salin, start/stop/restart, zona hapus terpisah (ketik hostname) |
| **Preset** | CRUD preset; memakai preset tetap meminta konfirmasi |
| **Log** | log hanya-tambah dengan filter |
| **Pengaturan** | saldo, batas lokal, preferensi form, muat ulang cache referensi |

Tanpa JS pun semua form tetap berfungsi; JS hanya menambah tema gelap, salin,
dialog konfirmasi, ringkasan biaya langsung, dan polling progres.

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
5. Web dashboard — **selesai** (`docs/STAGE-5.md`)
6. Docker, README instalasi Ubuntu, troubleshooting

Setiap tahap berhenti untuk ditinjau sebelum lanjut.
