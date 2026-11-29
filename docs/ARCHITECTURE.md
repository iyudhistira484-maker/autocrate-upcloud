# Arsitektur — autocrate-upcloud

Aplikasi internal untuk membuat dan mengelola Cloud Server UpCloud dari dua
antarmuka: bot Telegram dan web dashboard. Keduanya memakai satu service layer
yang sama sehingga perilaku, validasi, dan pengamanan biaya tidak pernah
berbeda antara bot dan web.

Dokumen ini adalah hasil Tahap 1. Isinya mengikat untuk tahap berikutnya.

---

## 1. Prinsip yang mengikat seluruh tahap

1. **Satu jalur ke UpCloud.** Hanya `app/upcloud/` yang boleh memanggil
   `https://api.upcloud.com`. Bot dan web tidak pernah memakai `httpx` langsung.
2. **Satu service layer.** `UpCloudService` memegang seluruh aturan bisnis:
   batas `MAX_SERVERS`, cek saldo, idempotensi pembuatan, urutan stop→tunggu→
   hapus, pencatatan log. Bot dan web hanya memformat keluaran.
3. **Token tidak pernah keluar.** `UPCLOUD_API_TOKEN` hanya ada di proses
   (env → `Settings` → header HTTP). Ada filter log yang menyensor nilai token,
   header `Authorization`, password sekali pakai, dan isi `.env`.
4. **Aman secara default.** `DRY_RUN=true` adalah default. Tidak ada satu pun
   panggilan tulis (create/start/stop/restart/delete) yang dieksekusi ke UpCloud
   selama `DRY_RUN=true`.
5. **Jangan mengarang data.** Zone, plan, template, dan harga selalu dari API
   dan di-cache 1 jam. Bila suatu detail tidak dapat dipastikan dari
   dokumentasi/spec, ia ditandai `VERIFIKASI` di kode, bukan diisi tebakan.
6. **Tidak ada operasi destruktif tanpa konfirmasi eksplisit** yang menyebut
   nama sumber daya (hostname VPS).

---

## 2. Struktur folder

```
autocrate-upcloud/
├── app/
│   ├── core/
│   │   ├── config.py               # Settings (pydantic-settings) + validasi runtime
│   │   ├── logging.py              # konfigurasi log + SecretRedactionFilter
│   │   ├── errors.py               # AppError + pemetaan error UpCloud → pesan Indonesia
│   │   ├── formatting.py           # format mata uang, tanggal, ukuran, status (id-ID)
│   │   ├── validation.py           # hostname, SSH key, storage, UUID, input teks
│   │   └── cli.py                  # `python -m app.core.cli hash-password`
│   ├── db/
│   │   ├── base.py                 # engine, SessionLocal, Base
│   │   ├── models.py               # Preset, ActivityLog, CreatedServer, Setting, Idempotency
│   │   ├── session.py              # dependency sesi SQLAlchemy
│   │   └── repository.py           # query terpusat (log, preset, registry, idempotensi)
│   ├── upcloud/
│   │   ├── client.py               # httpx.AsyncClient: auth, timeout, retry GET-only
│   │   ├── models.py               # dataclass/pydantic model respons API
│   │   ├── cache.py                # TTL cache untuk zone/plan/template/harga
│   │   ├── service.py              # UpCloudService (satu-satunya pintu bisnis)
│   │   └── dry_run.py              # emulasi aman: state machine & data palsu
│   ├── bot/
│   │   ├── main.py                 # Dispatcher, middleware izin, router
│   │   ├── keyboards.py            # inline keyboard (maks 2 tombol/baris)
│   │   ├── texts.py                # semua teks pesan (satu sumber)
│   │   ├── states.py               # FSM states
│   │   └── handlers/
│   │       ├── common.py           # /start /help, izin, Batal, Kembali
│   │       ├── create.py           # /create + wizard + konfirmasi
│   │       ├── servers.py          # /list, detail, start/stop/restart, hapus
│   │       ├── balance.py          # /balance
│   │       └── presets.py          # /presets
│   └── web/
│       ├── app.py                  # FastAPI: lifespan, middleware, error handler, healthz
│       ├── deps.py                 # PageContext, sesi, CSRF, flash, header keamanan
│       ├── forms.py                # parsing + validasi form server/preset
│       ├── pipeline.py             # job pembuatan/hapus dengan progres nyata
│       ├── security.py             # argon2, CSRF, rate limit login
│       ├── routes/
│       │   ├── auth.py             # login/logout, rate limit, CSRF
│       │   ├── servers.py          # daftar, buat, detail, aksi (fragmen server-side)
│       │   ├── presets.py          # CRUD preset
│       │   ├── logs.py             # log aktivitas + filter + paginasi
│       │   ├── settings.py         # pengaturan non-rahasia + diagnostik
│       │   └── telegram.py         # webhook bot (path rahasia + secret header)
│       ├── templates/
│       │   ├── base.html
│       │   ├── macros/             # ui.html (badge, dialog, paginasi), icons.html
│       │   ├── partials/           # cost_summary, job_status
│       │   └── pages/              # servers_list, server_create, server_detail, presets,
│       │                           # logs, settings, login, errors
│       └── static/
│           ├── css/tokens.css      # design token (terang + gelap)
│           ├── css/app.css         # komponen C01-C29
│           ├── js/app.js           # tema, salin, dialog, anti klik ganda, poll, estimasi
│           └── fonts/              # IBM Plex Sans/Mono (lokal, OFL 1.1)
├── deploy/                         # unit systemd + contoh Caddy/Nginx
├── scripts/                        # smoke test (dry run & web)
├── tests/
│   ├── conftest.py                 # fixture Settings, engine SQLite memory, respx router
│   ├── upcloud/                    # unit test client, cache, service (mock HTTP)
│   ├── core/                       # format, validasi, error mapping, security, CLI, deploy
│   ├── bot/                        # test handler FSM + otorisasi
│   └── web/                        # route HTML, CSRF, webhook, kontrak UI
├── docs/
│   ├── ARCHITECTURE.md             # dokumen ini
│   └── UPCLOUD-API.md              # kontrak API terverifikasi + catatan VERIFIKASI
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

Konvensi: modul Python `snake_case`, kelas `PascalCase`, tabel `snake_case`
plural, nama env `UPPER_SNAKE_CASE`. Tidak ada folder `utils/` generik —
fungsi bantu masuk ke modul bernama sesuai domain.

---

## 3. Lapisan dan alur

```
Telegram update ──► bot/handlers ─┐
                                  ├─► UpCloudService ─► UpCloudClient ─► api.upcloud.com
HTTP request   ──► web/routes ────┘         │
                                            └─► db/repository ─► SQLite
```

Aturan lapisan:

| Lapisan | Boleh tahu | Tidak boleh |
|---|---|---|
| `web/routes`, `bot/handlers` | service, repository, core | `httpx`, token, detail respons API mentah |
| `upcloud/service` | client, cache, repository | Jinja2, aiogram, `Request` |
| `upcloud/client` | `httpx`, `Settings` | SQLAlchemy, aturan bisnis |
| `db/repository` | SQLAlchemy | HTTP, format tampilan |

Siklus hidup proses (satu proses `app/web/app.py` untuk dashboard + bot webhook;
`app/bot/main.py` hanya untuk mode polling):

1. Muat `Settings`, konfigurasi logging (tanpa token).
2. Buat engine SQLite + `Base.metadata.create_all` (migrasi ringan idempoten).
3. Buat satu `AsyncClient` HTTP dan satu `UpCloudService` per proses;
   disimpan di `app.state`, dibagikan bot & web.
4. Registrasi router web; bila `TELEGRAM_USE_WEBHOOK=true`, dispatcher bot
   dipasang di proses yang sama dan `set_webhook` dipanggil saat start.
5. Shutdown: tutup client HTTP, dispose engine.

---

## 4. Kontrak `UpCloudService`

Semua signature async. Semua aksi tulis menerima `Actor` untuk log aktivitas.

```python
@dataclass(frozen=True)
class Actor:
    kind: Literal["telegram", "web", "system"]
    id: str            # Telegram user ID atau username admin
    label: str         # nama tampilan untuk log

async def get_account() -> AccountInfo
async def list_zones(refresh: bool = False) -> list[Zone]
async def list_plans(refresh: bool = False) -> list[Plan]
async def list_templates(zone: str | None = None, refresh: bool = False) -> list[Template]
async def get_price_book(refresh: bool = False) -> PriceBook
async def estimate_cost(spec: ServerSpec) -> CostEstimate
async def list_servers() -> list[ServerSummary]
async def get_server(uuid: str) -> ServerDetail
async def check_can_create(spec: ServerSpec) -> CreatePrecheck     # kuota, saldo, batas biaya
async def create_server(spec: ServerSpec, actor: Actor,
                        idempotency_key: str) -> CreateResult
async def start_server(uuid: str, actor: Actor) -> ServerDetail
async def stop_server(uuid: str, actor: Actor) -> ServerDetail
async def restart_server(uuid: str, actor: Actor) -> ServerDetail
async def destroy_server(uuid: str, confirm_hostname: str, actor: Actor) -> None
async def wait_for_state(uuid: str, target: str, *,
                         timeout: float,
                         on_progress: Callable[[ServerDetail, float], Awaitable[None]] | None = None) -> ServerDetail
```

`ServerSpec` (input tunggal untuk bot maupun web):

```python
@dataclass(frozen=True)
class ServerSpec:
    title: str              # diturunkan dari hostname
    hostname: str
    zone: str
    plan: str
    template_uuid: str
    storage_size_gb: int
    storage_tier: str       # mengikuti storage_tier plan
    ssh_public_keys: tuple[str, ...]
    create_password: bool = False
```

Catatan implementasi yang mengikat tahap 2:

- **Idempotensi.** `create_server` menulis baris `idempotency` (PK = sha256 dari
  key + actor) sebelum request. Key dibuat sekali per konfirmasi (UUID di sesi
  FSM / hidden field form). Bila proses mati setelah request terkirim, tahap
  pemulihan mencari server dengan hostname yang sama di `GET /server` sebelum
  mengizinkan percobaan ulang. Pembuatan **tidak** di-retry otomatis.
- **Retry.** Hanya GET yang di-retry (maks `UPCLOUD_MAX_RETRIES`, backoff
  eksponensial + jitter) untuk timeout/5xx/429. POST/PUT/DELETE tidak di-retry,
  kecuali aksi idempoten secara alami (start/stop) dan hanya setelah membaca
  status server terbaru.
- **Polling status.** `wait_for_state` melakukan GET tiap 5 detik dengan
  timeout `SERVER_STATE_TIMEOUT_SECONDS`, lalu berhenti dengan pesan jelas bila
  status `error` atau `maintenance`.
- **Dry run.** `dry_run.DryRunState` menyimpan VPS virtual di memori proses
  (UUID berawalan `dry-`), meniru urutan state `stopped → maintenance →
  started`, dan mengembalikan IP contoh dari rentang dokumentasi RFC 5737
  (`203.0.113.0/24`) agar jelas bukan IP nyata. Tidak ada satu pun request tulis.
- **Hapus.** Urutan wajib: `stop` (soft, timeout 60) → `wait_for_state("stopped")`
  → `DELETE /server/{uuid}?storages=1&backups=delete`. Konfirmasi memakai
  ketikan hostname persis (case-sensitive). Bila VPS sudah `stopped`, langkah
  stop dilewati. Bila timeout menunggu stopped, penghapusan dibatalkan.

---

## 5. Model data (SQLite / SQLAlchemy)

| Tabel | Kolom inti | Fungsi |
|---|---|---|
| `presets` | `id, name UNIQUE, zone, plan, template_uuid, template_title, storage_size_gb, storage_tier, notes, created_by, created_at, updated_at` | preset pembuatan cepat (fitur 6) |
| `activity_logs` | `id, created_at, actor_kind, actor_id, action, target_type, target_id, target_label, status, message, dry_run` | log aktivitas (fitur 7) |
| `created_servers` | `uuid PK, title, hostname, zone, plan, template_uuid, storage_size_gb, created_by_kind, created_by_id, created_at, destroyed_at` | registry VPS yang dibuat lewat aplikasi; dasar hitung kuota lokal & pencarian idempotensi |
| `settings` | `key PK, value, updated_at` | preferensi UI non-rahasia: `default_zone`, `default_plan`, `default_template_uuid`, `default_storage_size_gb` |
| `idempotency_keys` | `key PK, actor_kind, actor_id, action, state ENUM('pending','done','failed'), server_uuid, created_at, updated_at` | cegah pembuatan ganda & rekonsiliasi setelah crash |

Keputusan:

- **Tidak menyimpan kredensial.** Password awal VPS tidak pernah masuk DB; ia
  hanya dikembalikan sekali di respons pembuatan, ditampilkan sekali, lalu
  dihapus dari memori.
- **Sumber kebenaran kuota tetap UpCloud.** `MAX_SERVERS` dihitung dari
  `GET /server` (state selain `pending_delete`). `created_servers` hanya untuk
  atribusi pembuat dan deteksi duplikat.
- **Log append-only.** Tidak ada endpoint yang mengubah/menghapus log.
- **Waktu** disimpan UTC (`DateTime(timezone=True)`), ditampilkan di
  `DISPLAY_TIMEZONE`.

---

## 6. Bot Telegram

- Autentikasi: middleware `AllowedUsersMiddleware` memeriksa `from_user.id`
  terhadap `ALLOWED_TELEGRAM_IDS`; user lain mendapat satu balasan penolakan
  (tanpa detail) dan update dihentikan.
- Perintah: `/start`, `/create`, `/list`, `/balance`, `/presets`, `/help`.
  Tombol inline untuk navigasi; setiap layar punya `Kembali` dan `Batal`
  (maksimal 2 tombol per baris).
- Wizard `/create`: zone → plan (dikelompokkan per family) → OS → storage →
  hostname → SSH key → ringkasan biaya → konfirmasi. State disimpan di FSM
  (`MemoryStorage`; kunci `(chat_id, user_id)`), data sementara tidak menyentuh
  disk. Timeout state 15 menit.
- Hapus: `/list` → pilih VPS → detail → `Hapus` → bot meminta mengetik
  hostname → verifikasi → stop/tunggu/hapus → laporan.
- Format pesan: HTML (`parse_mode=HTML`), data teknis dalam `<code>` monospace,
  tanpa emoji dekoratif, maksimal 1 blok data per pesan.

## 7. Web dashboard

- Satu admin dari env (`ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` argon2id).
- Login: form POST + CSRF, rate limit per (IP, username) di memori proses,
  pesan error generik, session ID dirotasi setelah login (mencegah fixation).
- Session: cookie `HttpOnly`, `SameSite=Lax`, `Secure` otomatis bila
  `PUBLIC_BASE_URL` https atau `SESSION_COOKIE_SECURE=true`, TTL 12 jam,
  ditandatangani `SESSION_SECRET` (Starlette `SessionMiddleware`).
- CSRF: token acak per sesi, disisipkan ke semua form dan header HTMX
  (`X-CSRF-Token`); diverifikasi untuk setiap POST/PUT/PATCH/DELETE, termasuk
  request HTMX. Penolakan → 403 dengan halaman error yang jelas.
- Setiap aksi tulis memakai POST (bukan GET), dengan tombol `disabled` saat
  submit untuk mencegah klik ganda, ditambah kunci idempotensi di server.
- Halaman: `/login`, `/` (Server), `/servers/new`, `/servers/{uuid}`,
  `/presets`, `/logs`, `/settings`. Filter/pencarian/urut tabel lewat query
  string, hasil parsial HTMX untuk tabel dan status.

## 8. Keamanan

| Risiko | Mitigasi |
|---|---|
| Token bocor ke log/chat/frontend | `SecretStr`, filter redaksi log, `UpCloudClient` tidak pernah log header/body, error yang ditampilkan hanya `error_code` + pesan yang sudah dipetakan |
| Akses tidak sah ke bot | allowlist user ID, balasan penolakan tanpa informasi |
| Akses tidak sah ke web | argon2id, rate limit, cookie aman, CSRF, session rotation, tidak ada user self-registration |
| Pembuatan ganda | idempotency key + tombol disabled + rekonsiliasi hostname |
| Pembengkakan biaya | `MAX_SERVERS`, `MIN_CREDITS_REQUIRED`, `MAX_MONTHLY_COST`, ringkasan biaya wajib sebelum konfirmasi, `DRY_RUN=true` default |
| Injeksi | SQLAlchemy parametrik, autoescape Jinja2, allowlist karakter hostname, validasi SSH key, tidak ada `eval`/shell |
| XSS di respons HTMX | semua fragmen dirender server-side dengan autoescape; tidak ada `innerHTML` dari input pengguna |
| CSRF | token per sesi + cek `Origin`/`Referer` terhadap `PUBLIC_BASE_URL` |
| Path traversal | tidak ada endpoint file dinamis |

Validasi input (dipakai kedua antarmuka): hostname (RFC 1123, 1–63 per label,
huruf/angka/tanda hubung, tidak diawali/diakhiri tanda hubung), SSH key
(`ssh-ed25519`/`ssh-rsa`/`ecdsa-*`, base64 valid), ukuran storage (integer,
minimum ukuran template, maksimum 2048 GB), UUID v4, plan/template harus ada
pada cache API, zone harus ada dan `public == "yes"`.

---

## 9. Pemetaan error

`app/core/errors.py` menerjemahkan kegagalan UpCloud menjadi pesan Indonesia
yang menjelaskan penyebab dan solusi:

| Kondisi UpCloud | Kode aplikasi | Pesan (ringkas) |
|---|---|---|
| HTTP 401 / `AUTHENTICATION_FAILED` | `UpCloudAuthError` | Token API tidak valid atau kedaluwarsa. Periksa `UPCLOUD_API_TOKEN` di `.env`, lalu restart. |
| HTTP 402 | `UpCloudPaymentError` | Saldo akun tidak mencukupi. Tambah kredit di hub.upcloud.com lalu coba lagi. |
| HTTP 409 saat start/stop | `UpCloudConflictError` | Status VPS tidak mendukung aksi ini. Muat ulang detail VPS. |
| HTTP 404 | `UpCloudNotFoundError` | VPS tidak ditemukan. Kemungkinan sudah dihapus. Muat ulang daftar. |
| Timeout / 5xx berulang | `UpCloudUnavailableError` | UpCloud tidak merespons. Coba lagi beberapa saat; tidak ada perubahan yang dilakukan. |
| Batas `MAX_SERVERS` | `QuotaExceededError` | Batas VPS tercapai (`MAX_SERVERS`). Hapus VPS yang tidak dipakai atau ubah batas. |
| Validasi lokal | `ValidationError` | Pesan per field, ditampilkan di bawah input yang salah |

Setiap error yang tampil ke pengguna **tidak** memuat token, header, atau body
mentah dari UpCloud.

---

## 10. Design token & UI (dikerjakan Tahap 4)

Arsitektur web sudah menyiapkan tempatnya:

- `app/web/static/css/app.css` berisi **hanya** token dan komponen. Tidak ada
  utility ad-hoc di template; setiap kelas berasal dari komponen atau token.
- Token: warna netral (skala `--surface-0..3`, `--border`, `--text`,
  `--text-muted`), satu aksen kalem (`--accent`, `--accent-strong`,
  `--accent-contrast`), status (`--status-ok/warn/danger/info` + pasangan teks),
  tipografi IBM Plex Sans/Mono, ukuran 14px dasar dengan 4 langkah, spacing
  kelipatan 4px, radius 4–6px, border 1px, bayangan hampir tidak ada.
- Light/dark lewat `prefers-color-scheme` + atribut `data-theme` pada `<html>`
  (toggle manual disimpan di `localStorage`).
- Font di-self-host di `app/web/static/fonts/` agar tidak ada permintaan pihak
  ketiga dan tetap jalan di jaringan tertutup.

---

## 11. Konfigurasi dan operasional

- Seluruh konfigurasi lewat `.env`; `.env.example` adalah daftar lengkap.
- `DRY_RUN=true` default. Untuk mode nyata: isi token valid, set
  `DRY_RUN=false`, naikkan `MAX_SERVERS` sesuai kebutuhan.
- Log JSON-ish satu baris, level dari `LOG_LEVEL`, tanpa isi `.env`.
- Kesehatan: `GET /healthz` (proses hidup, tidak menyentuh DB/UpCloud) dan
  `GET /readyz` (membuktikan DB dapat **ditulis**, 200/503). Keduanya tanpa
  autentikasi dan tanpa data sensitif. `/readyz` sengaja tidak memanggil UpCloud:
  API lambat atau token kedaluwarsa bukan alasan me-restart container.
- Docker: satu image (Python 3.12-slim, user non-root, volume `/data`),
  `docker-compose.yml` menjalankan service `web` (port 8000, hanya localhost)
  dan opsional `bot` (profil `bot`, long polling). Image di-build dan diprobe di
  CI (`.github/workflows/ci.yml`), bukan hanya di mesin pengembang.
- Di balik reverse proxy: `TRUSTED_PROXY_HEADERS=true` **wajib** disertai proxy
  yang *menimpa* `X-Forwarded-For` (Caddy `header_up … {remote_host}`; Nginx
  `proxy_set_header … $remote_addr`). Aplikasi mengambil entri paling kanan,
  jadi header yang hanya ditambahkan (`$proxy_add_x_forwarded_for`) membuat rate
  limit login bisa dilewati dengan memutar nilai dari klien.

---

## 12. Rencana pengujian

| Lapisan | Cara uji |
|---|---|
| client UpCloud | `respx` memalsukan HTTP; uji header auth, retry GET saja, timeout, parsing, redaksi token |
| cache | TTL, refresh paksa, isolasi per endpoint |
| service | mock client; uji urutan stop→tunggu→hapus, idempotensi, batas kuota, dry run tidak menulis |
| bot | handler dipanggil dengan update palsu; uji allowlist, wizard, Kembali/Batal, konfirmasi hostname |
| web | `httpx.ASGITransport` + client TestClient; uji CSRF, rate limit login, HTMX fragment, escaping |
| core | format mata uang/tanggal/status, validasi hostname/SSH key, pemetaan error |

Target: `pytest` hijau tanpa akses jaringan. Test yang perlu jaringan ditandai
`@pytest.mark.integration` dan dilewati bila `UPCLOUD_API_TOKEN` tidak ada.

---

## 13. Tahapan

1. **Arsitektur, struktur folder, `.env.example`** ← dokumen ini.
2. Client UpCloud + unit test dengan mock.
3. Bot Telegram.
4. Design token, daftar komponen, sketsa layout tiap halaman —
   **selesai**, lihat `docs/DESIGN.md` (kontrak visual untuk Tahap 5).
5. Web dashboard.
6. Docker, README (instalasi Ubuntu), troubleshooting.
