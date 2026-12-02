# Rancangan: multi-akun UpCloud dalam satu instance

Status: **Tahap 1 (fondasi) SELESAI** — model akun, enkripsi token, migrasi
v1→v2, registri service per akun, dan CLI akun sudah ada dan teruji. Tahap 2–6
(rute `/a/{slug}`, UI, bot) belum dikerjakan. Lihat §7 untuk yang sudah jadi.

Keputusan pemilik proyek (2026-11-29): akun bisa ditambah beberapa; saat membuat
VPS pengguna memilih akun; **saldo kredit tidak ditampilkan** — yang tampil adalah
"berapa VPS dengan spek X masih bisa dibuat" dari batas resource akun; enkripsi
memakai kunci terpisah; satu bot dengan pemilih akun; nilai batas per akun
menggantikan nilai global.

## 1. Kondisi sekarang

Satu proses = satu akun, ditentukan satu nilai:

| Titik | Kode | Arti |
|---|---|---|
| konfigurasi | `Settings.upcloud_api_token` (`app/core/config.py:37`) | satu token untuk seluruh aplikasi |
| pembuatan client | `app/web/app.py:157`, `app/bot/main.py:94` | satu `UpCloudClient` + satu `UpCloudService` per proses |
| penyedia layanan | `app/web/deps.py:38` `get_service()` | semua route mengambil `app.state.service` |
| cache | `TTLCache` di dalam `UpCloudService` | cache zone/plan/template/harga milik satu akun |
| database | tabel tanpa kolom akun | preset, log, `created_servers`, idempotency, bot session |
| pengaman | `max_servers`, `min_credits_required`, `max_monthly_cost` | dihitung pada satu akun |

Bukan hanya konfigurasi: **tidak ada tempat** untuk menyimpan akun kedua, dan
belum ada mekanisme memilih akun per request.

## 2. Keputusan desain

### 2.1 Akun disimpan di database, bukan di `.env`

Alternatif yang ditolak: `UPCLOUD_API_TOKEN_2=...` di `.env`. Alasannya:

- jumlah akun menjadi tetap dan butuh restart untuk berubah;
- token tersebar di berkas yang harus diedit manual di server;
- tidak bisa menampilkan/mengelola akun dari UI, tidak bisa menonaktifkan akun
  tanpa menyentuh server;
- tidak ada tempat untuk metadata per akun (label, batas, zona default).

Token tetap **rahasia**: disimpan terenkripsi (lihat §2.3), tidak pernah
ditampilkan di UI/log, dan hanya dibaca saat membuat client.

### 2.2 Satu tabel `upcloud_accounts`

```python
class UpCloudAccount(Base):
    __tablename__ = "upcloud_accounts"

    id: int                      # primary key
    slug: str                    # unik, dipakai di URL: /a/{slug}/servers
    label: str                   # nama tampil, mis. "Produksi"
    username: str                # cache username UpCloud (diisi saat verifikasi)
    token_encrypted: str         # token terenkripsi (bukan plaintext)
    token_hint: str              # 4 karakter terakhir untuk ditampilkan
    is_active: bool              # akun nonaktif tidak bisa dipilih
    is_default: bool             # akun terpilih saat login
    # Batas per akun (menggantikan nilai global):
    max_servers: int             # 0 = pakai nilai dari .env
    min_credits_required: float | None
    max_monthly_cost: float | None
    dry_run: bool                # akun uji bisa tetap DRY_RUN walau global false
    created_at, updated_at
    last_checked_at, last_check_ok, last_check_message
```

Kolom `slug` dipakai di URL agar akun terlihat jelas saat multi-akun:

```text
/a/produksi/servers        /a/produksi/presets
/a/lab/servers             /a/lab/settings
```

Dengan satu akun, URL lama (`/servers`, `/presets`, …) tetap bekerja dan
diarahkan ke akun default — supaya tautan/bokmark lama tidak rusak.

### 2.3 Enkripsi token

Tiga pilihan, berurutan dari paling sederhana:

| Opsi | Cara | Kelebihan | Kekurangan |
|---|---|---|---|
| **A. Fernet dengan kunci dari `SESSION_SECRET`** | `cryptography.fernet` + kunci turunan HKDF | tidak ada nilai rahasia baru, langsung jalan | rotasi `SESSION_SECRET` = semua token mati |
| B. Kunci terpisah `ACCOUNTS_ENCRYPTION_KEY` | idem, kunci sendiri | rotasi sesi tidak memengaruhi token | satu rahasia baru untuk dioperasikan |
| C. Tanpa enkripsi, hanya izin berkas | plaintext di SQLite mode 600 | paling sederhana | siapa pun yang bisa membaca DB/backup bisa memakai token akun |

**Rekomendasi: B.** Alasan: `SESSION_SECRET` di dokumen instalasi dianjurkan
diganti bila bocor; kalau token ikut terikat ke nilai itu, penggantian sesi
berarti semua akun harus diisi ulang. `ACCOUNTS_ENCRYPTION_KEY` dibuat dengan
`python -m app.core.cli gen-secret` dan disimpan hanya di `/etc/autocrate/` atau
`.env`. Bila kunci hilang, token tidak bisa didekripsi → akun perlu diisi ulang
(perilaku yang jelas, bukan kehilangan data lain).

Token **tidak** pernah dikirim balik ke browser. Form hanya menerima token baru;
UI menampilkan `token_hint` (`…a1b2`).

### 2.4 Konteks akun per request

`get_service()` berubah dari "ambil satu service global" menjadi "ambil service
untuk akun pada request ini":

```python
def get_account(request: Request) -> UpCloudAccount:      # dari URL atau sesi
def get_service(request: Request) -> UpCloudService:      # dari AccountRegistry
```

`AccountRegistry` (baru, `app/upcloud/registry.py`) menyimpan
`dict[account_id, UpCloudService]` **per proses**, membuat service+client saat
pertama dipakai, dan menutup semuanya saat shutdown. Hal yang wajib dijaga:

- `TTLCache` tetap **per akun** (tidak boleh dibagi — zona/harga/plan berbeda);
- `DryRunState` juga per akun (server `dry-…` tidak boleh bocor antar akun);
- batas `max_servers` dihitung dari API akun itu sendiri;
- jumlah koneksi: satu `httpx.AsyncClient` per akun, ditutup di shutdown.

### 2.5 Pemilihan akun

| Cara | Kapan dipakai |
|---|---|
| URL `/a/{slug}/…` | selalu benar, bisa dibagikan, aman untuk multi-tab |
| Pemilih akun di header | navigasi cepat; mengubah tautan ke slug terpilih |
| Sesi (`session["account_slug"]`) | hanya untuk mengingat pilihan terakhir; bukan sumber kebenaran |

Aturan penting: **setiap perubahan data** (buat/hapus VPS, preset, pengaturan)
menyertakan slug akun di URL **dan** divalidasi ulang dari sesi/DB. Jangan
mengandalkan cookie saja — kalau tidak, dua tab untuk dua akun akan saling
menimpa.

### 2.6 Bot Telegram

Pilihan yang direkomendasikan: **satu bot, pemilih akun di dalam bot**.

- `/akun` menampilkan daftar akun + akun aktif untuk chat tersebut.
- Akun aktif disimpan di `bot_sessions` (kolom baru `account_id`), bukan di
  variabel global.
- Semua tombol/aksi menyertakan `account_id` di callback data agar tidak
  bergantung pada urutan pesan.
- Bila `ALLOWED_TELEGRAM_IDS` per akun berbeda, akun hanya muncul untuk ID yang
  diizinkan (tabel `account_access` — bisa ditambahkan nanti; versi pertama cukup
  satu daftar global).

Alternatif (ditolak untuk versi pertama): satu proses bot per akun. Itu berarti
satu token bot per akun, satu service systemd/container tambahan per akun, dan
pengguna harus tahu bot mana milik akun mana.

### 2.7 Migrasi database

`init_db()` saat ini hanya `create_all` — tidak bisa menambah kolom ke tabel yang
sudah ada. Multi-akun **wajib** mengubah tabel yang sudah berisi data, jadi perlu
langkah migrasi eksplisit (bukan Alembic, agar tetap ringan):

```python
SCHEMA_VERSION = 2   # naik dari 1

def migrate(engine) -> None:
    # 1. buat tabel upcloud_accounts
    # 2. bila tabel lama belum punya kolom account_id: ALTER TABLE ... ADD COLUMN
    #    account_id INTEGER NOT NULL DEFAULT 1
    # 3. isi akun #1 dari UPCLOUD_API_TOKEN di .env (label "Akun utama")
    # 4. unique index baru: (account_id, name) untuk presets
    # 5. catat versi di tabel schema_meta
```

Yang harus dijaga saat migrasi:

| Hal | Kenapa |
|---|---|
| Idempoten | `init_db()` dipanggil setiap start; migrasi harus aman diulang |
| Backup otomatis sebelum mengubah | `sqlite3 .backup` ke `/data/pre-v2-<waktu>.db` |
| Unique `presets.name` | harus jadi `(account_id, name)`, kalau tidak preset akun B menabrak akun A. SQLite tidak bisa mengubah constraint → buat ulang tabel |
| `created_servers.uuid` | UUID unik global di UpCloud, tapi tambahkan `account_id` untuk atribusi |
| `idempotency_keys` | kunci per akun: `(account_id, key)` |
| Data uji `dry_run` | partisi per akun supaya tidak bercampur |

Rollback: karena bentuk baru hanya *menambah* kolom/tabel, kode lama masih bisa
membaca DB yang sudah dimigrasi (kolom tambahan diabaikan). Ini alasan memilih
`ADD COLUMN` dengan default, bukan menulis ulang seluruh skema.

### 2.8 Yang tidak berubah

- Preset tetap per akun (bukan dibagi) — zona/plan/template berbeda antar akun.
- Log aktivitas per akun, tetapi halaman Log bisa menampilkan "semua akun"
  dengan penanda akun.
- Halaman Pengaturan menjadi per akun (saldo, batas, zona default) + satu
  halaman admin akun (`/accounts`) untuk tambah/ubah/nonaktifkan akun.
- `DRY_RUN` global tetap ada sebagai pengaman darurat: bila global `true`,
  **semua** akun dipaksa dry-run walau akunnya `dry_run=false`.
- `MAX_*` global tetap ada sebagai batas atas; nilai per akun tidak boleh
  melebihinya (atau: nilai per akun menang, dengan peringatan di UI).

## 3. Daftar pekerjaan

| # | Berkas | Perubahan | Perkiraan |
|---|---|---|---|
| 1 | `app/db/models.py` | model `UpCloudAccount`, `account_id` di 5 tabel, `schema_meta` | M |
| 2 | `app/db/migrate.py` (baru) | migrasi v1→v2 idempoten + backup | M |
| 3 | `app/upcloud/registry.py` (baru) | `AccountRegistry`, enkripsi token | M |
| 4 | `app/core/config.py` | `accounts_encryption_key`, `multi_account_enabled` | S |
| 5 | `app/web/deps.py` | `get_account`, `get_service` per akun, `page_context` | M |
| 6 | `app/web/routes/*` (24 route) | prefiks `/a/{slug}`, validasi akun | L |
| 7 | `app/web/routes/accounts.py` (baru) | CRUD akun + tombol "uji token" | M |
| 8 | `app/web/templates/*` | pemilih akun di header, halaman akun, penanda akun di judul | M |
| 9 | `app/bot/handlers/*` | `/akun`, `account_id` di callback & sesi | L |
| 10 | `app/web/app.py` | shutdown registry, route legacy → akun default | S |
| 11 | `tests/` | fixture 2 akun, isolasi cache/batas/preset, migrasi, akses silang | L |
| 12 | `docs/` | ARCHITECTURE, INSTALL (kunci enkripsi), STAGE-8, TROUBLESHOOTING | M |

Perkiraan besar: **~2.000–2.500 baris** perubahan (kode + tes + dokumen), dengan
bagian terbesar di 24 route web dan 5 berkas handler bot.

## 4. Risiko dan cara menahannya

| Risiko | Dampak | Penahan |
|---|---|---|
| Salah akun saat aksi destruktif | VPS di akun lain terhapus | Konfirmasi hostname **plus** nama akun; aksi hapus menampilkan akun di dialog; tes khusus |
| Token bocor lewat log/UI | Akun diambil alih | Enkripsi, `secrets_for_redaction` menyertakan semua token akun, tes "token tidak pernah muncul di HTML" |
| Cache tercampur antar akun | Harga/plan salah tampil | Cache di dalam `UpCloudService` per akun + tes regresi |
| Batas `MAX_SERVERS` dianggap global | Kuota terlampaui | Hitung per akun dari API akun itu; tes dengan 2 akun berbeda jumlah |
| Migrasi gagal di tengah | DB rusak | Backup otomatis, migrasi dalam satu transaksi, tes migrasi dari DB v1 berisi data |
| Dua tab beda akun | Aksi masuk akun salah | Slug akun di URL tiap form, bukan cookie |
| Lupa menonaktifkan akun lama | Aksi tak terduga | Nonaktif ≠ hapus; akun nonaktif hilang dari pemilih dan ditolak di server-side |

## 5. Usulan urutan pengerjaan (bertahap, tiap langkah bisa dirilis)

1. **Fondasi (tanpa UI baru)** — model akun, enkripsi, migrasi v1→v2 dengan akun
   tunggal dari `.env`, `AccountRegistry`. Semua tes lama harus tetap hijau:
   aplikasi tetap berperilaku seperti sekarang.
2. **Rute per akun** — prefiks `/a/{slug}` + redirect dari URL lama; pemilih akun
   di header; belum ada CRUD akun (akun kedua ditambahkan lewat CLI
   `python -m app.core.cli account-add`).
3. **CRUD akun di web** — halaman `/accounts`, tombol "uji token", aktif/nonaktif.
4. **Bot** — `/akun` + `account_id` di callback/sesi.
5. **Halaman Log lintas akun** + penanda akun di seluruh UI.
6. **Dokumentasi & panduan upgrade** untuk instalasi yang sudah berjalan.

Setiap langkah diakhiri CI hijau dan bisa di-merge terpisah, sehingga bila
prioritas berubah, pekerjaan yang sudah ada tetap berguna.

## 6. Pertanyaan yang perlu diputuskan sebelum mulai

1. **Jumlah akun**: 2 tetap (cukup pemilih sederhana) atau tak terbatas (perlu
   halaman CRUD + paginasi)? Rancangan ini mengasumsikan tak terbatas.
2. **Enkripsi**: setuju opsi B (`ACCOUNTS_ENCRYPTION_KEY` terpisah) atau cukup A
   (turunan `SESSION_SECRET`)?
3. **URL**: setuju `/a/{slug}/…` (URL lama diarahkan ke akun default), atau lebih
   suka pemilih akun berbasis cookie saja (lebih sederhana, tapi rawan salah akun
   saat dua tab)?
4. **Bot**: satu bot dengan pemilih akun (rekomendasi) atau satu bot per akun?
5. **Batas**: `MAX_SERVERS`/biaya per akun **menggantikan** nilai global, atau
   nilai global menjadi batas atas?

---

## 7. Tahap 1 — yang sudah dikerjakan

> **Pemetaan nomor.** Dokumen ini memakai dua penomoran yang berbeda:
> nomor **bagian** (`## 7`, `## 8`, …) dan nomor **tahap** rencana di §5.
> Sejak Tahap 3 (CRUD akun di web) dikerjakan menyusul bersama Tahap 1–2 dan
> dicatat di §8, judul bagian memakai nomor tahap yang sebenarnya:
>
> | Tahap (§5) | Bagian dokumen |
> |---|---|
> | 1 — Fondasi | §7 |
> | 2 — Rute per akun | §8 |
> | 3 — CRUD akun di web | §8 (bagian "Halaman akun", dikerjakan menyusul) |
> | 4 — Bot Telegram | §9 |
> | 5 — Log lintas akun | §10 |
> | 6 — Dokumentasi & panduan upgrade | §11 |

| Berkas | Isi |
|---|---|
| `app/db/models.py` | `UpCloudAccount`, `SchemaMeta`, `SCHEMA_VERSION = 2`, `DEFAULT_ACCOUNT_ID`; kolom `account_id` di `presets`, `activity_logs`, `created_servers`, `settings`, `idempotency_keys`, `bot_sessions`; unique preset menjadi `(account_id, name)` |
| `app/db/migrate.py` (baru) | migrasi idempoten v1→v2: `ADD COLUMN` untuk tabel biasa, **bangun ulang** `presets` (constraint unik), `settings`, `idempotency_keys` (primary key), backup otomatis `pre-v<N>-<waktu>.db` |
| `app/core/crypto.py` (baru) | `TokenCipher` (Fernet), `token_hint`, `mask_token`; menerima kunci Fernet 44 karakter atau frasa ≥32 karakter |
| `app/upcloud/accounts.py` (baru) | `AccountStore` (CRUD + `token_for`), `AccountSnapshot` (tanpa token), `AccountSettings.resolve` (batas per akun), `AccountRegistry` (satu service+client per akun) |
| `app/core/config.py` | `MULTI_ACCOUNT_ENABLED`, `ACCOUNTS_ENCRYPTION_KEY`; kunci enkripsi ikut disensor dari log; peringatan start bila multi-akun tanpa kunci |
| `app/core/cli.py` | `account-add`, `account-list`, `account-check`, `account-remove` (token hanya dari stdin/TTY, tidak pernah argv) |
| `app/db/repository.py` | `list_presets`, `get_preset`, `get_preset_by_name`, `list_created_servers`, `register_created_server`, `get_settings_map`, `set_setting(s)` menerima `account_id` (default 1 = perilaku lama) |

### Yang terbukti lewat tes

- `tests/core/test_migrate.py` (7): database v1 **berisi data** naik ke v2 tanpa
  kehilangan baris; backup dibuat dan masih berskema lama; nama preset kini unik
  per akun (akun 2 boleh memakai nama yang sama); migrasi idempoten 3×;
  token akun tidak pernah tersimpan plaintext.
- `tests/core/test_accounts.py` (30): token tidak ada di berkas SQLite mentah;
  kunci berbeda tidak bisa mendekripsi; slug valid/tidak & slug terpakai;
  akun terakhir tidak bisa dihapus; hanya satu akun default; ganti token
  menghapus metadata verifikasi; `DRY_RUN=true` global **selalu** menang;
  `AccountRegistry` memberi `service`, `cache`, dan `dry_state` **berbeda** per
  akun; service memakai token akun, bukan token `.env`; akun nonaktif ditolak;
  semua token akun ikut disensor dari log.
- Uji manual: aplikasi dengan DB v1 (berisi preset & log) dinyalakan → migrasi
  otomatis + backup, `/healthz`, `/readyz`, `/`, `/presets`, `/logs`, `/settings`,
  `/servers/new` semua 200, preset dan log lama tetap tampil.

### Bug yang ditemukan saat mengerjakan (dan sudah diperbaiki)

1. `Database.begin()` **tidak** melakukan commit (hanya menutup sesi) — dua akun
   yang ditambahkan berakhir sebagai satu baris dengan id yang sama. Semua
   penulisan di `AccountStore` kini `commit()` eksplisit.
2. `AppError` memakai `code`/`http_status` sebagai atribut kelas, sehingga
   `super().__init__(code=...)` melempar `TypeError`.
3. `gen-secret` menyuruh menyalin nilai ke `SESSION_SECRET` saja, padahal nilai
   itu juga dipakai untuk `ACCOUNTS_ENCRYPTION_KEY` — pesannya diperbaiki agar
   tidak mendorong orang memakai satu nilai untuk dua tujuan.
4. `_apply_env_file` versi pertama menulis ke `os.environ` dan mencemari proses
   (dua tes lain gagal). Diganti `_env_file` milik pydantic-settings.
5. `constrained_columns` dari SQLAlchemy berisi **nama kolom** (string), bukan
   dict; kode pertama salah mengindeks.
6. Migrasi awalnya menambah kolom `account_id` ke `settings`/`idempotency_keys`
   lalu membangun ulang tabel yang sama (kerja dua kali).

## 8. Tahap 2 — yang sudah dikerjakan (rute per akun + UI kapasitas)

| Berkas | Isi |
|---|---|
| `app/web/accounts.py` | `ActiveAccount`, `resolve_account/require_account`, `account_url`, `switch_account_url`, `canonical_url`; slug dibaca dari path `/a/{slug}/…` (bukan cookie) |
| `app/web/app.py` | registry dibuat di lifespan, middleware `attach_account`, router didaftarkan dua kali (tanpa & dengan prefiks `/a/{account_slug}`), pengalihan URL lama → `/a/{slug}` (307, hanya GET/HEAD), slug tak dikenal → **404** (bukan diam-diam akun default) |
| `app/web/deps.py` | `get_service` async (membaca runtime akun), `page_context` menyediakan `account`, `accounts`, `url_for`, `multi_account`, `registry_ready` |
| `app/upcloud/capacity.py` | `compute_capacity()` — berapa VPS lagi bisa dibuat per spec dari kuota cores/memory/storage + `MAX_SERVERS`; saldo hanya dipakai sebagai ambang tersembunyi |
| `app/web/routes/accounts.py` | `/accounts`: daftar, tambah, ubah, uji token, jadikan bawaan, aktif/nonaktif, hapus; token tidak pernah dikirim balik ke browser |
| `app/web/routes/{presets,settings}.py` | preset & setelan disimpan/dibaca **per akun**; akses silang lewat id ditolak; redirect tetap di akun aktif |
| Template | pemilih akun di sidebar, semua tautan/form memakai `url_for`, kartu “Kapasitas akun” di halaman buat VPS |

### Yang terbukti lewat tes

- `tests/web/test_multi_account.py` (27): dua akun dalam satu instance; preset dan
  setelan terpisah; preset akun lain tidak bisa dibuka lewat id; tautan nav tetap
  di akun aktif; slug asing → 404 tanpa membocorkan data; `/accounts` CRUD
  (tambah tanpa token/duplikat ditolak, uji token mencatat hasil, nonaktif
  menghilangkan akun dari pemilih, akun terakhir tidak bisa dihapus, tanpa
  `ACCOUNTS_ENCRYPTION_KEY` → 409 dengan pesan jelas); URL lama dialihkan ke
  akun bawaan (query dipertahankan), `/login`, `/healthz`, `/accounts` tidak.
- `tests/upcloud/...` kapasitas: batas kuota menentukan angka; saldo di bawah
  ambang hanya menghasilkan alasan tanpa nominal.
- Uji manual (mock UpCloud, dua token berbeda): produksi menampilkan 3 VPS,
  lab kosong, kuota lab 2 core → semua spec “—”, dan halaman buat VPS produksi
  menampilkan `Maksimal lagi = 3`. Tidak ada nominal saldo di HTML mana pun.

### Bug yang ditemukan saat mengerjakan Tahap 2

1. Registry membuat `UpCloudClient` sungguhan di tes (koneksi keluar gagal);
   ditambahkan jalur `client_factory` untuk injeksi.
2. `asyncio.Lock` di registry tidak bisa dipakai lintas thread saat service akun
   disiapkan dari thread; diganti `threading.Lock`.
3. `require_account` async sempat dipanggil tanpa `await` di route akun
   (coroutine tidak pernah jalan) — ada tes regresi untuk ini.
4. Checkbox `Form("on")`: nilai kosong dianggap “tidak dikirim”, sehingga akun
   tidak pernah bisa dinonaktifkan; form sekarang dibaca mentah.
5. Halaman `/accounts` sempat ikut teralihkan ke `/a/{slug}/accounts`.
6. `/a/{slug}` yang tidak ada dulu jatuh ke akun default — berbahaya untuk aksi
   destruktif; sekarang 404.
7. Middleware akun berjalan di luar `SessionMiddleware` sehingga
   `request.session` belum ada; akses sesi dibuat aman.

### Audit Tahap 2 — bug yang ditemukan setelah rilis tahap (dan diperbaiki)

Audit dilakukan dengan menjalankan aplikasi nyata (bukan hanya tes) memakai mock
UpCloud dua token, plus log server. Yang ditemukan:

1. **Kritis — proteksi klik-ganda mati total.** `idempotency_keys` punya primary
   key gabungan `(account_id, key)` sejak skema v2, tetapi repository masih
   `session.get(IdempotencyKey, key)` → `InvalidRequestError`; error ditelan
   `except` sehingga kunci tidak pernah diklaim dan pemeriksaan “sudah pernah
   diproses” tidak berjalan. Kini memakai identity dict + `account_id`.
2. **Redirect keluar dari akun.** `POST /a/lab/servers` mengalihkan ke
   `/servers/jobs/…` (tanpa prefiks) → jatuh ke akun bawaan. Semua redirect
   internal sekarang lewat `redirect_to(request, path)`.
3. **Log tercampur antar akun.** `list_logs` tidak memfilter `account_id` dan
   `add_log` tidak mengisinya. Halaman Log kini per akun, dan setiap penulisan
   log (web, pipeline, preset, setelan, akun) membawa `account_id`.
4. **`?preset=<id>` selalu membaca akun bawaan** sehingga preset akun sendiri
   “tidak ditemukan”, sementara preset akun lain justru bisa dipakai. Kini
   dibatasi ke akun aktif.
5. **Logout dari halaman berprefiks 404.** Form memakai `/a/{slug}/logout` yang
   tidak pernah didaftarkan; logout kembali ke `/logout`.
6. **Preferensi form lintas akun.** Halaman buat VPS membaca setelan tanpa
   `account_id`, sehingga default zone/plan akun lain ikut terpakai.
7. **Mode tunggal menampilkan menu Akun** dan form tambah akun yang tidak
   berpengaruh; kini halaman `/accounts` hanya menjelaskan cara mengaktifkan
   multi-akun dan menu disembunyikan.
8. **Slug akun pernah dibaca dari sesi** sebagai cadangan; dihapus agar akun
   hanya ditentukan URL (dua tab dua akun tidak saling menimpa).

Setiap butir punya tes regresi di `tests/web/test_multi_account.py`.

### Uji menyeluruh Tahap 1–2 — bug tambahan (gelombang 2)

Uji ulang dengan aplikasi nyata, dua akun + anonim, menyasar **isolasi di level
job/pipeline** (bukan hanya halaman) dan kesesuaian dengan keputusan produk:

9. **Job bisa dibuka dari akun lain.** `WebFlowStore.owned_by()` hanya
   memeriksa aktor, bukan akun. `GET /a/produksi/servers/jobs/{key}` milik akun
   `lab` mengembalikan 200 **beserta hostname VPS akun lab**. Kini `owned_by()`
   dan `take_password()` wajib mencocokkan `account_id`.
10. **Kunci idempotensi lintas akun.** Karena butir 9, mengirim ulang
    `idempotency_key` milik akun lain membuat POST dialihkan ke job akun lain
    (data hostname ikut terbawa). Sekarang key hanya dicocokkan di akun aktif;
    POST membuat job baru di akun yang benar.
11. **Nominal saldo masih tampil** di `/settings` (“Saldo kredit USD 42,50”) dan
    di bot `/balance`, bertentangan dengan keputusan produk (saldo tidak
    ditampilkan; cukup kemampuan). Keduanya kini menampilkan status
    (“Cukup untuk pembuatan VPS” / “di bawah ambang minimum”) tanpa angka.
12. **Satuan kuota storage salah.** `resource_limits.storage_total` dari
    `/account` satuannya **MiB**, tetapi ditampilkan dan dihitung sebagai GB
    (50 GB menjadi “51200 GB”), sehingga batas storage praktis tidak pernah
    membatasi. Kini dikonversi MiB → GiB di `compute_capacity` dan `/settings`.
13. **Form preset menyimpan ke akun bawaan.** `action` pada
    `preset_form.html` ditulis harfiah `/presets` (tanpa `url_for`), sehingga
    menyimpan preset dari `/a/lab/presets/new` menulis ke akun default —
    bertentangan dengan aturan “slug akun hanya dari URL”.
14. **`POST /presets/new` menghasilkan 422 JSON.** Path itu diserap rute
    `/presets/{preset_id}` (`int_parsing`) sehingga pengguna aplikasi HTML
    menerima JSON. Ditambahkan rute jaring pengaman yang mengembalikan 303 +
    pesan.
15. **Atribusi pembuat lintas akun.** `get_created_server()` hanya memakai
    `uuid`; detail server akun B bisa menampilkan pembuat dari baris akun A.
    Kini menerima `account_id`.
16. **`ACCOUNTS_ENCRYPTION_KEY` tidak divalidasi.** Kunci kosong, < 32
    karakter, atau **sama dengan `SESSION_SECRET`** semuanya lolos
    `startup_problems()`; yang terakhir bertentangan dengan keputusan opsi B.
    Ketiganya kini dilaporkan sebagai masalah startup.

Hasil akhir uji: **500 test lulus** (1 dilewati: integrasi live UpCloud tanpa
token), ruff bersih, cakupan 86%. Uji manual tambahan yang lulus: konkurensi 8
POST paralel → satu job/satu VPS; migrasi DB v1 → skema 2 lalu aplikasi berjalan
di atasnya; webhook Telegram (404/403/400/200); CLI semua subcommand; halaman
error 404 ber-HTML dan redirect anonim ke `/login`; semua template ter-compile
dengan filter asli; 12 halaman akun tidak memuat nominal saldo.

**Keputusan kapasitas (sudah dikerjakan):** kuota core/memori hanya dihitung
dari VPS yang berjalan (`started`/`maintenance`); VPS `stopped`/`error` tidak
lagi mengurangi sisa kuota, tetapi tetap memakai slot `MAX_SERVERS`
(`is_active`). Lihat `ServerSummary.consumes_quota` dan
`test_vps_stopped_tidak_memakai_kuota_tapi_tetap_memakai_slot`.

## 9. Tahap 4 — multi-akun di bot Telegram

Satu bot melayani beberapa akun; pemilihan akun per chat, bukan per pengguna
(sebuah chat bisa dipakai bergantian, dan pilihan harus jelas untuk chat itu).

| Berkas | Isi |
|---|---|
| `app/bot/accounts.py` (baru) | `BotAccountResolver`: baca/simpan pilihan di `bot_sessions.account_id`, `choices()` untuk pemilih, `resolve()` → `BotAccount` (service akun itu), fallback ke akun bawaan bila pilihan nonaktif/hilang |
| `app/bot/middleware.py` | `AccountScopeMiddleware` mengganti `service` di data handler dengan service akun aktif; `ActivityMiddleware` (sebelumnya **tidak pernah terdaftar**) kini dipasang dan mencatat `account_id` |
| `app/bot/handlers/accounts.py` (baru) | `/akun`, tombol Akun di menu, callback `act:acc:{id}` |
| `app/bot/handlers/{servers,presets,create}.py` | log, atribusi pembuat, idempotensi, dan preset memakai akun aktif |
| `app/bot/main.py` | `build_dispatcher(..., registry=…)`; urutan middleware AccountScope → Activity |
| `app/web/app.py` | webhook meneruskan `app.state.registry` ke dispatcher |

Aturan yang dijaga tes:

- Pilihan akun disimpan per `chat_id`; chat lain tidak terpengaruh.
- Perintah memakai service akun pilihan, dan tiap akun punya service sendiri
  (cache harga & dry-state terpisah).
- Akun nonaktif tidak bisa dipilih; bila akun yang sudah dipilih dinonaktifkan,
  bot jatuh ke akun bawaan **dan memberi tahu** (tidak berpindah diam-diam).
- Callback `act:acc:` dengan id tak dikenal / bukan angka ditolak tanpa 500.
- Mode satu akun (`MULTI_ACCOUNT_ENABLED=false`): semua helper kembali ke
  service global, menu tidak menampilkan tombol Akun.

Tes: `tests/bot/test_multi_account_bot.py` (9 kasus). Uji manual dengan
aplikasi nyata + webhook: `/akun` → daftar akun, klik akun lab → baris
`bot_sessions` chat 111 berisi `account_id` akun lab, `/balance` memakai akun itu,
dan `activity_logs` mencatat `bot_error` dengan `account_id` yang benar per akun.

## 10. Tahap 5 — Log lintas akun

Halaman Log tetap **per akun** sebagai bawaan. Admin bisa meminta satu daftar
gabungan lewat `?akun=semua`, dan setiap baris diberi penanda akun
(`activity_logs.id` berurutan global, jadi tanpa penanda baris dari akun berbeda
tampak seperti satu urutan).

| Perilaku | Hasil |
|---|---|
| `/a/lab/logs` | hanya log akun lab |
| `/a/lab/logs?akun=semua` | semua akun + penanda akun per baris + keterangan di atas tabel |
| `/a/lab/logs?akun=produksi` | log akun lain yang disebut eksplisit (untuk admin) |
| `/a/lab/logs?akun=ngawur` | kembali ke akun aktif — URL aneh **tidak** membuka semua akun |
| filter `q`, aksi, status, aktor, periode | tetap berlaku di kedua mode |
| mode satu akun | pemilih akun tidak dirender sama sekali |

Berkas: `app/web/routes/logs.py` (`_resolve_account_filter`, `_account_choices`,
`_account_names`), `app/web/templates/pages/logs.html` (select akun + penanda),
`app/web/static/css/app.css` (kolom tambahan, termasuk tampilan mobile).

Tes: 6 kasus di `tests/web/test_multi_account.py` (bawaan per akun, lintas akun,
filter akun lain, slug tak dikenal, filter lain tetap jalan, tidak ada duplikat).
Uji manual: 37 log dari 4 akun → halaman per akun 8/7 baris, `?akun=semua` 20 + 17
baris pada dua halaman, `?akun=produksi` 7 baris.

## 11. Tahap 6 — panduan upgrade

`docs/UPGRADE-MULTI-AKUN.md`: langkah untuk instalasi berjalan (satu akun dari
`.env`) → multi-akun tanpa kehilangan data.

Isi: backup SQLite dengan `.backup` (bukan `cp`, karena WAL), membuat
`ACCOUNTS_ENCRYPTION_KEY`, `db-init` sebelum aplikasi baru dinyalakan,
memindahkan token `.env` ke akun database dengan `account-add --from-env`,
checklist verifikasi 17 butir, penanganan masalah (kunci salah, akun tidak
muncul, halaman 404, data lama "hilang"), cara kembali ke versi lama, dan
catatan keamanan.

Perintah CLI baru yang dibutuhkan panduan (sebelumnya tidak ada):

- `account-add --from-env` — ambil token dari `UPCLOUD_API_TOKEN` tanpa diketik
  ulang dan tanpa masuk riwayat shell.
- `account-add --min-credits` / `--max-monthly-cost` — batas per akun dari CLI.

Alur panduan **diuji ujung ke ujung** pada DB v1 asli (1 preset, 21 log):
`db-init` → skema 2 + backup `pre-v1-….db`, `account-add --from-env` → akun 1
bawaan, aplikasi baru jalan dengan `/healthz` ok, `/readyz` ready, URL lama 307 ke
`/a/produksi/…`, preset & log lama utuh, `/settings` 200, dan `/a/ngawur/` 404.
Skenario kunci salah juga diuji: halaman menampilkan pesan "Token akun tidak bisa
didekripsi: ACCOUNTS_ENCRYPTION_KEY berbeda dari saat token disimpan" (409),
persis seperti yang dijanjikan panduan §5.

### Status rencana multi-akun

Keenam tahap di §5 **selesai dan sudah di `main`**:

| Tahap | Isi | PR |
|---|---|---|
| 1 | Fondasi: model akun, enkripsi, migrasi v1→v2, `AccountRegistry` | #4 |
| 2 | Rute `/a/{slug}/…`, redirect URL lama, pemilih akun, kapasitas | #4 |
| 3 | CRUD akun di web (`/accounts`, uji token, aktif/nonaktif, bawaan) | #4 |
| 4 | Bot Telegram: `/akun` + `account_id` di semua jalur | #5 |
| 5 | Log lintas akun (`?akun=semua` + penanda akun) | #6 |
| 6 | `docs/UPGRADE-MULTI-AKUN.md` | #6 |

Yang **belum** ada dan bukan bagian rencana awal (kandidat berikutnya bila
dibutuhkan): halaman Log mengingat pilihan `?akun=semua`, dan pemilih akun di
halaman detail server.
