# Tahap 5 — Dashboard web

Dashboard FastAPI + Jinja2 di atas `UpCloudService` yang sama dengan bot. Tidak
ada panggilan UpCloud yang ditulis ulang di route: validasi, precheck saldo/kuota,
pembuatan, polling status, dan penghapusan semuanya lewat service layer.

Status pengujian: **339 test lulus, 1 dilewati** (`tests/web` 101 test), `ruff`
bersih. Integrasi UpCloud nyata tetap dilewati tanpa kredensial.

Jalankan dengan `python -m app.web.app` (entry point `main()` memanggil uvicorn
satu worker di `0.0.0.0:8000`) atau
`uvicorn app.web.app:create_app --factory --port 8000`.

## Berkas

| Berkas | Isi |
|---|---|
| `app/web/app.py` | `build_web_app`: urutan middleware (sesi → TrustedHost → header keamanan), lifespan (DB + client), handler error 403/404/500/`AppError`, `/healthz`, `/static` |
| `app/web/deps.py` | `PageContext`, `get_settings/service/db/actor`, CSRF (`ensure_csrf_token`, `csrf_guard` 403), flash satu-kali, `LoginRequired`, IP klien (opsional `X-Forwarded-For`), header keamanan + CSP |
| `app/web/security.py` | argon2id `hash_password`/`verify_password`/`needs_rehash`, token CSRF, `LoginRateLimiter` per IP+username |
| `app/web/forms.py` | `parse_server_form` (hostname, zone, plan, template, storage, SSH/password) dan `parse_preset_form`; error per field + ringkasan |
| `app/web/pipeline.py` | `WebFlowStore` (job + kunci idempotensi), `run_create_job`, tahap progres nyata, password sekali tampil lalu dihapus dari store |
| `app/web/templating.py` | Jinja env: filter `currency`, `dt`, `uuid_short`, autoescape, helper format |
| `app/web/routes/auth.py` | `GET/POST /login` (rate limit, rotasi sesi, pesan generik), `POST /logout` |
| `app/web/routes/servers.py` | `GET /`, `/servers/new`, `POST /servers/estimate`, `POST /servers`, `GET /servers/jobs/{key}` + `/status`, `GET /servers/{uuid}`, `POST .../power`, `POST .../delete` |
| `app/web/routes/presets.py` | daftar, buat, ubah, hapus, pakai (`POST /presets/{id}/use` → prefill form) |
| `app/web/routes/logs.py` | log hanya-tambah dengan filter aksi/status/aktor/periode + pencarian, paginasi |
| `app/web/routes/settings.py` | status akun & saldo, batas lokal, preferensi form default, muat ulang cache referensi |
| `app/web/templates/` | `base.html`, `macros/{ui,icons}.html`, 10 halaman, 2 partial (`cost_summary`, `job_status`) |
| `app/web/static/` | `css/tokens.css` + `css/app.css` (token Tahap 4, tanpa build step), `js/app.js`, font IBM Plex lokal (OFL 1.1), `favicon.svg` |
| `tests/web/` | 101 test: auth, server, preset, log/pengaturan, kontrak UI |
| `tests/core/test_db_base.py` | path & folder SQLite, inisialisasi tabel dari folder baru |

## Rute

| Metode | Rute | Keterangan |
|---|---|---|
| GET | `/` | tabel VPS: cari, filter status, sortir (`nama`, `status`, `biaya`, `zone`), paginasi |
| GET | `/servers/new` | form satu halaman; `?preset=<id>` mengisi zone/plan/OS/storage |
| POST | `/servers/estimate` | fragmen HTML ringkasan biaya (dipanggil JS saat isian berubah) |
| POST | `/servers` | membuat job, redirect ke halaman progres |
| GET | `/servers/jobs/{key}` dan `/status` | progres bertahap; `/status` hanya fragmen untuk polling |
| GET | `/servers/{uuid}` | detail, IP/UUID dengan tombol salin, aksi daya, zona hapus |
| POST | `/servers/{uuid}/power` | `start`/`stop`/`restart` |
| POST | `/servers/{uuid}/delete` | hapus server + storage, wajib mengetik hostname persis |
| GET/POST | `/presets`, `/presets/new`, `/presets/{id}/edit`, `/presets/{id}`, `/presets/{id}/delete`, `/presets/{id}/use` | CRUD preset, konfirmasi tetap diminta saat dipakai |
| GET | `/logs` | log + filter, `LOG_PAGE_SIZE` baris per halaman |
| GET/POST | `/settings`, `POST /settings/cache/refresh` | akun, batas, preferensi, cache |
| GET | `/healthz` | JSON status ringkas (`dry_run`, versi) tanpa data rahasia |

## Keputusan teknis

1. **Tanpa HTMX runtime.** Spesifikasi menyebut HTMX; yang dipakai adalah
   protokolnya saja (`HX-Request` header, fragmen HTML dari server) dengan
   `fetch` ~60 baris di `app.js`. Alasannya: CSP `script-src 'self'` tanpa
   `unsafe-inline`/CDN, dan halaman tetap berfungsi penuh tanpa JS. Konsekuensi:
   estimasi biaya diperbarui saat isian berubah, poll progres tetap 1 detik.
2. **Pembuatan VPS asinkron.** `POST /servers` tidak menahan request menunggu
   status `started`; job disimpan di `WebFlowStore` (memori proses) dan halaman
   progres mem-poll `/servers/jobs/{key}/status`. Tahap yang tampil adalah tahap
   nyata dari service, bukan animasi.
3. **Anti klik ganda dua lapis.** `form_id` + `idempotency_key` ditulis sebelum
   request dikirim; kiriman kedua dengan kunci sama diarahkan ke job yang sama,
   bukan membuat server baru. Tombol juga dinonaktifkan (`aria-busy`).
4. **Password sementara tidak dipersistensi.** Hanya ada di `WebFlowStore`
   dalam memori, ditampilkan sekali di halaman hasil (`take_password`), lalu
   dihapus; tidak masuk DB, log, maupun template setelah itu.
5. **DRY_RUN tegas.** Membuat VPS berjalan terhadap `DryRunState` (UUID
   `dry-…`). Start/stop/restart/hapus pada UUID nyata ditolak dengan
   `DryRunBlockedError` (409) yang menyuruh mengubah `DRY_RUN=false` — bukan
   berpura-pura berhasil.
6. **Storage minimum 10 GB.** API menolak storage lebih kecil dari 10 GB, jadi
   prefill, clamp form, dan validasi memakai `max(size template, 10)`.
   Prefill biaya yang belum lengkap tidak menampilkan angka apa pun.
7. **Biaya tidak pernah dikarang.** Harga diambil dari `/price`; bila zone tidak
   punya baris storage (`de-fra1` di fixture), total ditampilkan `—` beserta
   alasannya.
8. **Preferensi form** (zone/plan/template/storage/SSH default) disimpan di tabel
   `settings` dan menang atas tebakan default dari API.
9. **Log hanya-tambah.** Tidak ada rute ubah/hapus log; setiap aksi tulis
   (login, buat, daya, hapus, preset, pengaturan, muat ulang cache) tercatat
   dengan aktor `web:<username>`.

## Keamanan

- Login argon2id (rehash otomatis bila parameter berubah), rate limit
  `LOGIN_RATE_LIMIT_ATTEMPTS` per jendela waktu per IP+username, pesan galat
  tidak membedakan username salah vs password salah, `next` hanya path internal.
- Cookie sesi ditandatangani `SESSION_SECRET`, `HttpOnly`, `SameSite=Lax`,
  `Secure` otomatis bila `PUBLIC_BASE_URL` https, rotasi saat login/logout.
- CSRF wajib pada semua POST (termasuk `/login` dan `/logout`); token tidak
  cocok → **403** dengan halaman error, bukan 400.
- Header: CSP tanpa `unsafe-inline`, `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: same-origin`, HSTS bila https. `TrustedHostMiddleware`
  aktif kecuali `ALLOWED_HOSTS` berisi `*`.
- Token UpCloud dan hash password tidak pernah dirender; halaman Pengaturan
  hanya menampilkan status "terisi"/"kosong".
- Semua input divalidasi di `forms.py` + `app/core/validation.py` (hostname,
  UUID template, zone/plan harus ada di daftar API, storage minimum/maksimum).
- `MAX_SERVERS` dan `MIN_CREDITS_REQUIRED` dicek sebelum POST ke UpCloud.

## Verifikasi yang dilakukan

```bash
.venv/bin/python -m pytest tests -q     # 339 passed, 1 skipped
.venv/bin/python -m ruff check app tests
```

- `tests/web/test_ui_states.py` menjaga kontrak visual secara statis: skala spasi
  4px, maksimal 4 ukuran teks, radius ≤ 8px (kecuali badge), hanya satu token
  bayangan, tema gelap mendefinisikan ulang semua warna dasar, breakpoint
  `767px`/`1024px`, kontrol 36px desktop → 44px di bawah 1024px, `:focus-visible`
  dengan cincin fokus, skip-link, tepat satu `<h1>` per halaman, tidak ada hex
  langsung di komponen, dan **kontras** pasangan teks/latar ≥ 7:1 serta tombol
  aksen vs teks putih ≥ 4,5:1.
- Smoke test dengan `httpx.MockTransport` (fixture API nyata): login, daftar,
  form buat, fragmen estimasi (`USD 7,50` untuk 25 GB), pembuatan DRY_RUN
  end-to-end sampai `started` + password sekali tampil, detail, log, pengaturan.

## Batasan yang jujur

- **Belum dilihat di browser sungguhan.** Chromium/Playwright tidak bisa dipasang
  di lingkungan ini, jadi tampilan 360/768/1440px dan mode gelap diverifikasi
  lewat asersi CSS/DOM, bukan tangkapan layar. Yang belum bisa dipastikan:
  pembungkusan teks panjang pada hostname sangat panjang, dan tinggi baris tabel
  setelah font IBM Plex benar-benar dimuat.
- `WebFlowStore` menyimpan job di memori proses: restart aplikasi menghapus
  riwayat progres (server di UpCloud tetap ada, daftar `/` membacanya dari API).
  Jalankan satu worker uvicorn; multi-worker butuh store bersama (belum dibuat).
- Store job punya batas 40 entri; job lama dibuang tanpa notifikasi.
- Polling status memakai interval tetap 1 detik dengan backoff saat gagal;
  tidak ada SSE/WebSocket.
- `/healthz` tidak memeriksa koneksi UpCloud (sengaja: tidak boleh memicu
  rate limit saat health check).

## Bug yang ditemukan dan diperbaiki selama tahap ini

| Gejala | Sebab | Perbaikan |
|---|---|---|
| Job terlihat "membuat" tapi DB kosong | lifespan menimpa `app.state.db` yang disuntikkan test | lifespan hanya membuat DB bila `engine` dan `db` belum ada |
| Preferensi Pengaturan tidak muncul di form | kunci `default_zone` dibaca sebagai `zone` | peta `PREFS_TO_FORM`, dan preferensi tersimpan diproses sebelum prefill API |
| Tombol daya pada VPS nyata di DRY_RUN melempar `KeyError` | `DryRunState` tidak mengenal UUID nyata | `DryRunBlockedError` (409) dengan pesan cara mematikan DRY_RUN |
| Pesan galat CSRF 400 | `AppError` tanpa `ForbiddenError` | `ForbiddenError` (403) di `csrf_guard` |
| Label aksi log tampil `create_preset` | label hanya tersedia untuk halaman lain | `action_label` diteruskan ke template log |
| Ringkasan biaya tidak pernah berubah saat isian diganti | form menandai `data-estimate-form` tanpa skrip | fetch ke `/servers/estimate` dengan debounce 350 ms, tanpa mengarang angka saat gagal |
| `python -m app.web.app` gagal start: `unable to open database file` | folder induk berkas SQLite (mis. `/data`) belum ada | `ensure_sqlite_directory()` di `engine_from_settings`; 6 test baru di `tests/core/test_db_base.py` |
