# Tahap 6 — Docker, instalasi Ubuntu, troubleshooting

Tahap terakhir: aplikasi bisa dipasang, dijalankan, dan dirawat di server
sendiri. Tidak ada perubahan arsitektur; yang ditambah adalah jalur operasional
dan dua kekurangan yang ternyata menghalangi start bersih.

Status: **372 test lulus, 1 dilewati**, `ruff` bersih, smoke alur web lulus di
venv minimal (hanya `requirements.txt`).

## Berkas baru

| Berkas | Isi |
|---|---|
| `Dockerfile` | multi-stage `python:3.12-slim`: venv dibangun terpisah, runtime tanpa compiler, user non-root UID 10001, `/data` sudah di-chown, `HEALTHCHECK` ke `/healthz`, satu worker uvicorn |
| `.dockerignore` | `.env`, `*.db`, `/data`, `tests/`, `docs/`, `.venv` tidak masuk image |
| `docker-compose.yml` | service `web` (port `127.0.0.1:8000`) + profile `bot` untuk polling; volume `autocrate-data`; `cap_drop: ALL`, `no-new-privileges`, log rotate 10 MB × 3 |
| `deploy/autocrate-web.service` | unit systemd dengan `ProtectSystem=strict`, `ReadWritePaths=/var/lib/autocrate`, `NoNewPrivileges`, `MemoryDenyWriteExecute`, `UMask=0077` |
| `deploy/autocrate-bot.service` | unit polling, urutan setelah web (SQLite satu penulis) |
| `deploy/Caddyfile.example`, `deploy/nginx.conf.example` | reverse proxy TLS dengan header yang sesuai (`X-Forwarded-For`, HSTS, batas body 1 MB) |
| `app/core/cli.py` | `hash-password`, `gen-secret`, `check-config`, `db-init` |
| `app/web/routes/telegram.py` | endpoint webhook bot (path rahasia + secret header) |
| `scripts/smoke_web.py` | smoke alur dashboard mandiri (tanpa `tests/`, bisa jalan di image) |
| `docs/INSTALL-UBUNTU.md` | panduan Docker dan systemd, termasuk TLS, update, back-up |
| `docs/TROUBLESHOOTING.md` | 10 kelompok masalah dengan gejala → sebab → perbaikan |

## Keputusan

1. **Satu image, dua peran.** Container `web` menjalankan dashboard; bila
   `TELEGRAM_USE_WEBHOOK=true` bot ikut di dalamnya (tidak butuh container
   tambahan). Polling memakai image yang sama dengan `command:` berbeda di
   profile `bot`. Compose sengaja **tidak** menyalakan keduanya sekaligus:
   Telegram hanya mengizinkan satu jalur update per token, dan dua proses bot
   akan saling berebut `getUpdates`.
2. **Port hanya di localhost.** `127.0.0.1:8000:8000` agar tidak pernah terbuka
   langsung ke internet; TLS dan pembatasan laju ada di reverse proxy.
   `--proxy-headers` uvicorn sengaja tidak dipakai karena `TRUSTED_PROXY_HEADERS`
   di aplikasi sudah menangani `X-Forwarded-For` secara eksplisit (dan hanya
   bila dinyalakan).
3. **Image tanpa root dan tanpa compiler.** Dependensi dibangun di stage
   builder; stage runtime hanya membawa `/opt/venv` + kode + `ca-certificates`,
   `curl` (healthcheck), `tzdata` (WIB). `apt-get upgrade` ikut dijalankan agar
   patch keamanan base image masuk.
4. **Webhook opsional tapi benar.** Path rahasia (bukan `/webhook`), header
   `X-Telegram-Bot-Api-Secret-Token` dibandingkan dengan `hmac.compare_digest`,
   path salah → 404 (tidak membocorkan path benar), secret salah → 403, body
   bukan JSON → 400, update tidak valid → 200 (agar Telegram tidak mengulang
   terus), dan kegagalan `set_webhook` hanya dicatat — dashboard tetap naik.
5. **CLI tanpa argumen rahasia.** Password hanya dibaca dari prompt TTY atau
   stdin, karena argumen baris perintah terlihat di `ps` dan riwayat shell.
   `check-config` hanya mencetak status ("terisi"/"kosong"/"2 ID"), tidak pernah
   nilai.
6. **Smoke test mandiri.** `scripts/smoke_web.py` menulis respons API contoh di
   dalam berkasnya sendiri, jadi bisa dijalankan di image produksi (tanpa folder
   `tests/`) untuk membuktikan dependensi runtime cukup.

## Dua bug yang ditemukan saat menulis panduan

Keduanya baru terlihat ketika aplikasi benar-benar dijalankan dari nol:

| Gejala | Sebab | Perbaikan |
|---|---|---|
| `python -m app.web.app` gagal: `unable to open database file` | folder induk berkas SQLite (`/data`) belum ada | `ensure_sqlite_directory()` di `app/db/base.py`, dipakai `engine_from_settings()`; dipakai juga oleh `db-init` dan bot |
| `python -m app.core.cli hash-password` → `No module named app.core.cli` | README dan `.env.example` menyebut perintah yang belum pernah dibuat | `app/core/cli.py` + 9 test |

Selain itu, `python -m app.web.app` sebelumnya tidak punya entry point sama
sekali (hanya factory untuk uvicorn); sekarang ada `main()` yang menjalankan
uvicorn satu worker.

## Verifikasi yang dilakukan

```bash
.venv/bin/python -m pytest tests -q          # 372 passed, 1 skipped
.venv/bin/python -m ruff check app scripts tests

# dependensi runtime saja (persis isi image), tanpa dev deps:
python3 -m venv /tmp/minenv && /tmp/minenv/bin/pip install -r requirements.txt
/tmp/minenv/bin/python -m scripts.smoke_web  # SEMUA LANGKAH OK
/tmp/minenv/bin/python -m app.bot.main       # gagal rapi (exit 2) karena env kosong

# start nyata di luar test:
DATABASE_URL=sqlite+pysqlite:////tmp/appdata/sub/autocrate.db python -m app.web.app
curl -fsS http://127.0.0.1:8000/healthz      # {"status":"ok","dry_run":true}
python -m app.core.cli check-config          # ringkasan tanpa rahasia
python -m app.core.cli db-init               # membuat folder + tabel
```

Test baru tahap ini: 13 webhook (`tests/web/test_webhook.py`), 9 CLI
(`tests/core/test_cli.py`), 6 path/folder SQLite (`tests/core/test_db_base.py`),
dan 11 berkas deployment (`tests/core/test_deploy_files.py`).

Diuji juga dengan server sungguhan (bukan TestClient): uvicorn di
`127.0.0.1:8011` dengan env nyata → `/healthz` 200, `/login` 200, CSS & JS 200,
akses `/` tanpa sesi → 303 ke `/login`, login → 303, semua halaman 200,
`Host: jahat.example` → 400 (TrustedHost), header CSP, nosniff,
X-Frame-Options, Referrer-Policy, dan Cache-Control terkirim, dan token tidak
muncul di log (0 kemunculan).

## Batasan yang jujur

- **Image Docker belum pernah benar-benar dibangun.** Docker/Podman tidak
  tersedia di lingkungan pengembangan ini, jadi `Dockerfile` dan
  `docker-compose.yml` diverifikasi lewat pembacaan + YAML parse + reproduksi
  isi image dengan venv bersih (`/tmp/minenv`), bukan `docker build`. Langkah
  pertama saat mencoba: `docker compose build` lalu
  `docker compose exec web python -m scripts.smoke_web`.
- **Unit systemd belum dijalankan** (tidak ada systemd di sandbox). Nama
  direktif sudah dicek terhadap manual systemd, tetapi `systemd-analyze verify`
  belum dijalankan. Setelah menyalin, jalankan
  `sudo systemd-analyze verify /etc/systemd/system/autocrate-web.service`.
- **Webhook Telegram belum diuji dengan Telegram sungguhan.** Yang diuji adalah
  jalur HTTP-nya (secret, path, validasi update, kegagalan handler) dan
  `set_webhook` yang gagal tanpa jaringan tidak mematikan dashboard.
- Integrasi UpCloud nyata tetap dilewati tanpa kredensial (`UPCLOUD_LIVE_TEST=1`).
- UI masih belum dilihat di browser sungguhan (batasan yang sama seperti Tahap 5).
- `deploy/*.example` adalah contoh; domain, path sertifikat, dan email ACME
  harus disesuaikan dan tidak diuji terhadap Caddy/Nginx nyata.

## Setelah ini

Aplikasi lengkap sesuai permintaan: bot Telegram + dashboard web di atas satu
service layer, `DRY_RUN=true` sebagai default, dokumentasi pemasangan dan
perawatan. Langkah pertama di server nyata yang disarankan:

1. `DRY_RUN=true`, pasang, login, cek Pengaturan (saldo & referensi terbaca).
2. Buat satu VPS di DRY_RUN, lihat progres, hapus.
3. Coba bot (`/start`, `/balance`, `/list`).
4. Baru `DRY_RUN=false` dan buat satu VPS murah untuk uji nyata.
