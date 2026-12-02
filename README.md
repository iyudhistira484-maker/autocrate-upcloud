# PiuVps

Membuat dan mengelola Cloud Server UpCloud dari **bot Telegram** dan
**web dashboard**, memakai satu service layer yang sama.

> Nama produk di antarmuka adalah **PiuVps**; nama paket, image, dan repo tetap
> `autocrate-upcloud` agar pemasangan yang sudah berjalan tidak perlu diubah.

> Status: **v1.2.0** — siap dipakai. Arsitektur, client UpCloud + service layer,
> bot Telegram, dashboard web, **multi-akun UpCloud** (Tahap 1–6), Docker
> Compose, panduan instalasi Ubuntu, panduan upgrade, troubleshooting, serta CI
> GitHub Actions (tes, build image + probe container, validasi berkas deploy) dan
> workflow rilis (image GHCR + GitHub Release). **591 test** tanpa jaringan,
> `ruff` bersih, lisensi MIT.
>
> Batasan: belum diuji terhadap akun UpCloud **nyata** (semua tes memakai API
> palsu; prosedur aman di `docs/LIVE-TEST.md`), dan UI belum diperiksa di browser
> sungguhan selama pengembangan lokal — image-nya dibuktikan di CI
> (`docs/STAGE-6.md`, `docs/STAGE-7.md`).

## Pasang cepat (image rilis)

```bash
docker pull ghcr.io/iyudhistira484-maker/autocrate-upcloud:1.0.0
```

`docker-compose.yml` di repo memakai `build:`, jadi untuk memakai image rilis
ganti baris itu dengan `image:`:

```yaml
services:
  web:
    image: ghcr.io/iyudhistira484-maker/autocrate-upcloud:1.0.0
```

Sisanya sama: `cp .env.example .env`, isi `SESSION_SECRET`,
`ADMIN_PASSWORD_HASH`, `TELEGRAM_BOT_TOKEN`, lalu `docker compose up -d`.
Langkah lengkap ada di [`docs/INSTALL-UBUNTU.md`](docs/INSTALL-UBUNTU.md).
Upgrade instalasi lama (satu akun → multi-akun):
[`docs/UPGRADE-MULTI-AKUN.md`](docs/UPGRADE-MULTI-AKUN.md).

## Dokumen

| Berkas | Isi |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | prinsip, struktur folder, lapisan, model data, keamanan, rencana uji |
| [`docs/UPCLOUD-API.md`](docs/UPCLOUD-API.md) | endpoint & field yang dipakai, catatan `VERIFIKASI` |
| [`docs/STAGE-2.md`](docs/STAGE-2.md) | hasil Tahap 2: modul, keputusan, bug yang diperbaiki, batas pengujian |
| [`docs/STAGE-3.md`](docs/STAGE-3.md) | hasil Tahap 3: perintah bot, alur, keputusan, bug, cara verifikasi |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Tahap 4: design token, kontras terukur, komponen, sketsa layout, aturan aksesibilitas |
| [`docs/STAGE-5.md`](docs/STAGE-5.md) | hasil Tahap 5: rute dashboard, keputusan, keamanan, verifikasi, batasan |
| [`docs/STAGE-6.md`](docs/STAGE-6.md) | hasil Tahap 6: Docker, systemd, webhook bot, CLI, verifikasi, batasan |
| [`docs/STAGE-7.md`](docs/STAGE-7.md) | hasil Tahap 7: CI, `/readyz`, perbaikan IP di balik proxy, sinkronisasi dokumen |
| [`docs/DEPLOY-VPS.md`](docs/DEPLOY-VPS.md) | **deploy ke VPS dari nol**: 3 jalur (coba cepat, https+Caddy, systemd), checklist pasca-pasang |
| [`docs/PEMULIHAN.md`](docs/PEMULIHAN.md) | runbook: lupa sandi, database rusak/restore, token gagal didekripsi, bot mati, backup harian |
| [`docs/RILIS.md`](docs/RILIS.md) | cara merilis versi baru: bump, changelog, tag, verifikasi |
| [`CHANGELOG.md`](CHANGELOG.md) | riwayat versi: fitur, 24 bug yang diperbaiki, keputusan produk, batasan |
| [`docs/MULTI-ACCOUNT-PLAN.md`](docs/MULTI-ACCOUNT-PLAN.md) | rancangan multi-akun UpCloud: model data, enkripsi token, migrasi, risiko, urutan kerja |
| [`docs/UPGRADE-MULTI-AKUN.md`](docs/UPGRADE-MULTI-AKUN.md) | panduan upgrade instalasi berjalan dari satu akun (`.env`) ke multi-akun, dengan checklist verifikasi |
| [`docs/LIVE-TEST.md`](docs/LIVE-TEST.md) | cara menguji ke akun UpCloud **nyata** dengan aman (baca-saja, token tidak pernah dibagikan) |
| [`docs/INSTALL-UBUNTU.md`](docs/INSTALL-UBUNTU.md) | pemasangan langkah demi langkah di Ubuntu 22.04/24.04 (Docker dan systemd) |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | masalah umum: start, login, token, pembuatan VPS, bot, tampilan, log |
| [`.env.example`](.env.example) | seluruh konfigurasi yang dibaca aplikasi |

## Ringkasan stack

Python 3.12 · FastAPI · aiogram 3 · httpx (async) · SQLAlchemy + SQLite ·
Jinja2 + CSS bertoken sendiri (tanpa build step) + JS ~240 baris · Docker Compose.

## Mulai cepat

```bash
git clone https://github.com/iyudhistira484-maker/autocrate-upcloud.git
cd autocrate-upcloud
cp .env.example .env

# Tanpa Docker: buat venv dulu agar CLI bisa dipakai
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python -m app.core.cli hash-password   # → ADMIN_PASSWORD_HASH (bungkus kutip tunggal)
python -m app.core.cli gen-secret      # → SESSION_SECRET
python -m app.core.cli check-config    # periksa tanpa membocorkan nilai

docker compose up -d --build           # dashboard di http://127.0.0.1:8000
docker compose --profile bot up -d     # bila memakai bot mode polling
```

Biarkan `DRY_RUN=true` sampai semua alur (buat, start/stop, hapus) dicoba tanpa
menyentuh server nyata. Panduan lengkap: [`docs/INSTALL-UBUNTU.md`](docs/INSTALL-UBUNTU.md).
Masalah? [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

### Menjalankan tanpa Docker

```bash
python -m app.web.app        # dashboard, uvicorn satu worker di 0.0.0.0:8000
python -m app.bot.main       # bot mode polling (proses terpisah)
```

Untuk produksi tanpa Docker pakai unit systemd di [`deploy/`](deploy).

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
| **Pengaturan** | status saldo, batas lokal, preferensi form, muat ulang cache referensi |
| **Akun** (`/accounts`) | multi-akun: tambah/ubah akun, uji token, akun bawaan, aktif/nonaktif |

Tanpa JS pun semua form tetap berfungsi; JS hanya menambah tema gelap, salin,
dialog konfirmasi, ringkasan biaya langsung, dan polling progres.

## Bot Telegram

Dua cara jalan, pilih satu (Telegram hanya mengizinkan satu jalur per token):

- **webhook** — `TELEGRAM_USE_WEBHOOK=true`, `TELEGRAM_WEBHOOK_SECRET`, dan
  `TELEGRAM_WEBHOOK_PATH` acak. Bot berjalan di dalam proses dashboard, jadi
  cukup satu container. Perlu `PUBLIC_BASE_URL` https yang bisa dijangkau
  Telegram.
- **polling** — `TELEGRAM_USE_WEBHOOK=false`, jalankan `python -m app.bot.main`
  (atau `docker compose --profile bot up -d`).

| Perintah | Isi |
|---|---|
| `/start` | menu utama |
| `/create` | wizard zone → plan → OS → storage → hostname → SSH → ringkasan → konfirmasi |
| `/list` | daftar VPS dengan paginasi, detail, start/stop/restart, hapus |
| `/balance` | status saldo (tanpa nominal) dan batas resource akun |
| `/presets` | buat cepat dari preset (konfirmasi tetap diminta) |
| `/akun` | pilih akun UpCloud untuk chat ini (multi-akun; pilihan dipakai semua perintah) |
| `/help` | ringkasan perintah |

Hanya ID di `ALLOWED_TELEGRAM_IDS` yang dilayani. Pembuatan menunggu status
`started`, lalu mengirim IP + cara login. Hapus selalu dua langkah: tombol, lalu
mengetik hostname persis.

## Operasional

| Perintah | Kegunaan |
|---|---|
| `python -m app.core.cli hash-password` | hash argon2id untuk `ADMIN_PASSWORD_HASH` (input dari prompt, tidak lewat argumen) |
| `python -m app.core.cli gen-secret` | `SESSION_SECRET` acak 64 karakter |
| `python -m app.core.cli version` | cetak versi aplikasi (sumber: `pyproject.toml`) |
| `python -m scripts.bump_version minor` | naikkan versi di `pyproject.toml` + `app/__init__.py` + kerangka CHANGELOG |
| `python -m app.core.cli check-config` | ringkasan konfigurasi + daftar masalah, tanpa nilai rahasia |
| `python -m app.core.cli db-init` | buat tabel SQLite (idempoten) |
| `python -m scripts.smoke_web` | uji alur dashboard penuh tanpa jaringan/akun UpCloud |
| `python -m scripts.smoke_dry_run` | uji alur service (butuh folder `tests/`, hanya untuk pengembangan) |
| `GET /healthz` | proses hidup, tanpa menyentuh DB/UpCloud (`{"status":"ok","version":"7","dry_run":true}`) |
| `GET /readyz` | siap melayani: DB benar-benar bisa **ditulis** (200/503) |

Operasional: `python -m app.core.cli check-config --env-file /etc/autocrate/autocrate.env`
memeriksa konfigurasi di luar direktori proyek tanpa mencetak nilai rahasia.

## Struktur singkat

```
app/core      konfigurasi, validasi, format, error, logging, CLI
app/upcloud   client HTTP + service layer (dipakai bot & web)
app/db        SQLAlchemy models, repository, session
app/bot       aiogram: middleware, states, keyboards, handlers
app/web       FastAPI: routes, templates, static, pipeline job
deploy/       unit systemd + contoh Caddy/Nginx
docs/         arsitektur, API, per tahap, instalasi, troubleshooting
scripts/      smoke test
tests/        519 test (core, upcloud, bot, web)
.github/      workflow CI (tes, build image, validasi deploy)
```

## Tahapan

1. Arsitektur, struktur folder, `.env.example` — **selesai**
2. Client UpCloud + unit test dengan mock — **selesai** (`docs/STAGE-2.md`)
3. Bot Telegram — **selesai** (`docs/STAGE-3.md`)
4. Design token, daftar komponen, sketsa layout — **selesai** (`docs/DESIGN.md`)
5. Web dashboard — **selesai** (`docs/STAGE-5.md`)
6. Docker, README instalasi Ubuntu, troubleshooting — **selesai** (`docs/STAGE-6.md`)
7. CI, endpoint kesiapan, pengerasan rilis — **selesai** (`docs/STAGE-7.md`)

## Lisensi

[MIT](LICENSE). Pakai, ubah, dan sebarkan bebas; tanpa jaminan apa pun.
Font IBM Plex disertakan dengan lisensi SIL Open Font License 1.1
(`app/web/static/fonts/`).
