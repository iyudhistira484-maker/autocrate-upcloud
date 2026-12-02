# Changelog

Format mengikuti [Keep a Changelog](https://keepachangelog.com/id/1.1.0/) dan
[Semantic Versioning](https://semver.org/lang/id/).

## [1.1.0] — 2026-12-02

Rilis ini menutup celah keamanan pada dependensi dan menambah metrik untuk
alerting. **Disarankan update dari 1.0.0.**

### Ditambahkan

- **Metrik Prometheus `/metrics`**: request per path berpola, histogram latensi,
  aksi per hasil, durasi aksi UpCloud, jumlah VPS per akun, dan `build_info`
  (versi + mode). Rute hanya didaftarkan bila `METRICS_ENABLED=true` **dan**
  `METRICS_TOKEN` terisi; tanpa token hasilnya 404. Scrape memakai
  `Authorization: Bearer <token>` atau `?token=`. Label tidak memuat hostname,
  IP, nama akun, maupun nominal uang.
- **Dependabot**: pip mingguan (patch + minor digabung, maks 5 PR), GitHub
  Actions dan image Docker bulanan.
- **Job CI `audit`**: `pip-audit` dijalankan pada setiap PR.
- **`python -m scripts.bump_version patch|minor|major|X.Y.Z`**: menaikkan versi
  di `pyproject.toml` dan `app/__init__.py` sekaligus, plus kerangka bagian baru
  di CHANGELOG. Idempoten.
- **`docs/RILIS.md`**: prosedur rilis 5 langkah, aturan pre-release, dan cara
  membatalkan tag yang salah.
- **`scripts/mock_upcloud_api.py`**: API UpCloud palsu untuk melihat dashboard
  dengan data contoh (`python -m scripts.mock_upcloud_api --port 8062`).
- **`python -m app.core.cli version`**: cetak versi aplikasi.
- **`LICENSE` (MIT)**, `pyproject.toml` sebagai sumber versi tunggal, dan
  workflow rilis `release.yml` (tag `v*` → verifikasi → image GHCR multi-arch →
  GitHub Release dari CHANGELOG).

### Diperbaiki

- **6 dependensi dengan celah keamanan**: `cryptography` 44.0.0 (12 celah —
  pustaka yang mengenkripsi token akun), `python-multipart` 0.0.20 (12),
  `aiohttp` 3.11.18 (83), `starlette` 0.41.3 (14), `jinja2` 3.1.5 (2),
  `pydantic-settings` 2.13.0 (1). `pip-audit` kini melaporkan
  "No known vulnerabilities found".
- `/metrics` dialihkan 307 ke prefiks akun oleh middleware multi-akun sebelum
  rute sempat berjalan; kini terdaftar sebagai path publik.
- `/healthz` melaporkan `"version": "7"` (nomor tahap pengembangan) alih-alih
  versi rilis; kini berasal dari `pyproject.toml`.
- `aiogram` 3.34.0 tidak dapat di-import di Python 3.11; dipin ke 3.29.1.

### Ditambahkan (lanjutan)

- **`docs/PEMULIHAN.md`**: runbook pemulihan — lupa sandi admin, database
  rusak/terhapus (termasuk langkah restore yang sudah diuji), token akun gagal
  didekripsi, container restart terus, bot tidak merespons, dan pasang backup
  harian. Disertai tabel pesan galat → penyebab → perbaikan.
- **4 tes pemulihan** (`tests/core/test_restore.py`): `sqlite3 .backup`
  menghasilkan salinan utuh, token tetap bisa dibaca setelah restore, kunci
  salah ditolak dengan pesan jelas, `db-init` idempoten pada hasil restore.

### Perbaikan penting

- **Hapus akun tidak memeriksa VPS di dalamnya.** Menghapus akun yang masih
  punya VPS menelan tokennya, sehingga VPS **tetap hidup dan tetap ditagih** di
  UpCloud tetapi tidak bisa dikelola dari dashboard (yatim). Kini penghapusan
  ditolak dengan pesan jumlah VPS; jalur paksa (`--force` di CLI, ketik slug di
  dialog web) untuk kasus VPS sudah dihapus manual. VPS yang sudah dihancurkan
  (`destroyed_at` terisi) tidak dihitung.

### Catatan upgrade dari 1.0.0

Tidak ada perubahan skema database dan tidak ada variabel wajib baru.
`METRICS_TOKEN` opsional: selama kosong, `/metrics` tidak ada.

## [1.1.1] — 2026-12-02

Perbaikan bug yang bisa membuat VPS yatim, plus runbook pemulihan.

### Diperbaiki

- **Hapus akun tidak memeriksa VPS di dalamnya.** Menghapus akun yang masih
  punya VPS menelan token terenkripsinya, sehingga VPS **tetap hidup dan tetap
  ditagih** di UpCloud tetapi tidak bisa dikelola dari dashboard. Kini
  penghapusan ditolak dengan pesan jumlah VPS; jalur paksa (`--force` di CLI,
  atau mengetik slug akun di dialog web) untuk kasus VPS sudah dihapus manual.
  VPS yang sudah dihancurkan (`destroyed_at` terisi) tidak dihitung.
- Peringatan "VPS tetap hidup dan tetap ditagih" kini tampil **di dialog**
  konfirmasi, bukan baru muncul sebagai galat setelah gagal.
- `python -m app.core.cli account-remove` mencetak pesan galat yang terbaca,
  bukan representasi objek.

### Ditambahkan

- **`docs/PEMULIHAN.md`**: runbook 8 bagian — lupa sandi admin, database
  rusak/terhapus (langkah restore sudah diuji), token akun gagal didekripsi,
  container restart terus, VPS/akun yatim, bot tidak merespons, lupa
  `METRICS_TOKEN`, dan pemasangan backup harian. Disertai tabel pesan galat →
  penyebab → perbaikan.
- **4 tes pemulihan** (`tests/core/test_restore.py`) yang menguji prosedur
  restore benar-benar bekerja, bukan hanya mendokumentasikannya.

### Catatan upgrade dari 1.1.0

Tidak ada perubahan skema, tidak ada variabel baru.

## [1.1.2] — 2026-12-02

Perbaikan tiga jebakan pemasangan baru dan panduan deploy langkah-demi-langkah.
**Disarankan update bila Anda pernah gagal login padahal sandi benar.**

### Diperbaiki

- **Login mustahil lewat http bila `PUBLIC_BASE_URL` memakai https.** Cookie
  sesi dikirim dengan atribut `Secure`, browser membuangnya di atas http, lalu
  `POST /login` ditolak **403 "Sesi kedaluwarsa atau token keamanan tidak
  cocok"** meskipun sandi benar. Dua pengaturan baru:
  `ALLOW_INSECURE_HTTP=true` (mematikan HSTS sekaligus cookie `Secure`) dan
  `SESSION_COOKIE_SECURE=false`. Kombinasi `https` + `ALLOW_INSECURE_HTTP=true`
  kini dilaporkan saat startup, bukan gagal diam-diam.
- **HSTS dikirim untuk host http**, memaksa browser mengingat https pada host
  yang tidak punya TLS.
- **Pemasangan baru dengan multi-akun aktif tetapi belum ada akun** menjawab
  **404 "Akun tidak ditemukan"** di halaman utama — terbaca seperti aplikasi
  rusak. Kini dialihkan `303` ke `/accounts` (halaman Akun). `/metrics`,
  `/healthz`, `/readyz`, `/login`, `/logout`, dan `/static` tetap tidak
  dialihkan.
- `check-config` melaporkan nilai contoh `.env.example`
  (`ganti-dengan-token-upcloud`) sebagai **"belum diisi (masih contoh)"**,
  bukan "terisi" yang menyesatkan.

### Ditambahkan

- **`scripts/setup_env.py`**: menyiapkan `.env` pemasangan baru — sandi admin
  diminta tersembunyi lalu di-hash, `SESSION_SECRET` dan
  `ACCOUNTS_ENCRYPTION_KEY` dibuat acak dan dijamin berbeda, `ALLOWED_HOSTS`
  dan `PUBLIC_BASE_URL` diisi dari domain, cookie `Secure`/HSTS dimatikan
  otomatis untuk akses http, `chmod 600`, tidak menimpa `.env` yang ada, dan
  diakhiri `check-config`.
- **`docs/DEPLOY-VPS.md`**: panduan deploy dari VPS kosong — tiga jalur (coba
  cepat `http://IP:8000`, produksi https dengan Caddy, systemd tanpa Docker),
  prasyarat token, checklist lima pemeriksaan pasca-pasang, langkah
  `DRY_RUN=false`, prosedur update, dan penjelasan penyebab login 403.

### Catatan upgrade dari 1.1.1

Tidak ada perubahan skema. Bila Anda memakai **http** (IP:8000): set
`ALLOW_INSECURE_HTTP=true` dan `SESSION_COOKIE_SECURE=false`. Bila memakai
**https**: tidak ada yang perlu diubah.

## [1.2.0] — 2026-12-02

Identitas baru **PiuVps**, dua bug tombol yang membuat aplikasi terasa rusak,
dan bot yang jauh lebih lengkap. **Disarankan update.**

### Diperbaiki

- **Tombol "Buat VPS" di bot tidak melakukan apa pun.** Callback `act:create`
  dipancarkan tanpa satu pun handler yang menanganinya: menekan tombol hanya
  memunculkan ikon jam lalu menghilang, tanpa galat di log. Wizard hanya bisa
  dimulai lewat `/create`. Kini tombol dan perintah memakai satu jalur yang sama
  (`_mulai_wizard`), dengan 6 tes penjaga yang menekan setiap tombol menu.
- **Dashboard terasa "tidak bisa diklik" saat belum ada akun.** Semua menu
  mengembalikan `303 /accounts` berulang tanpa penjelasan. Sekarang halaman Akun
  punya blok **"Mulai di sini"** bernomor dengan tautan membuat token UpCloud,
  formulir diberi jangkar `#tambah`, menu yang belum berguna disembunyikan, dan
  sidebar menampilkan tombol **Tambah akun UpCloud**.
- **Perintah bot yang salah ketik dibalas diam.** `/lst` tidak menghasilkan apa
  pun sehingga bot terlihat mati. Kini dijawab dengan petunjuk + menu.
- `scripts/bump_version.py` tidak menyinkronkan `ARG APP_VERSION` di `Dockerfile`
  (sejak diperbaiki di 1.1.3, kini dijaga tes).

### Ditambahkan

- **Identitas PiuVps**: logo SVG (dua tumpuk server, ungu–teal), favicon,
  tipografi merek, judul dan tema browser.
- **Bot**: banner anime pada `/start` dan `/help`, caption menu, dan tombol
  **Bantuan** pada menu utama. Bila berkas banner tidak ada, bot tetap bekerja
  (jatuh ke teks) — dijaga tes.
- **Desain dashboard**: token warna baru (indigo-violet + gradien merek),
  radius berlapis (`sm/md/lg/xl`), tiga tingkat bayangan, sorotan merek di
  sidebar, panel berlapis, dan navigasi dengan indikator aktif. Doktrin desain di
  `docs/DESIGN.md` diperbarui agar tetap anti dekorasi: gradien merek dibatasi
  pemakaiannya dan dijaga tes.

### Catatan upgrade dari 1.1.x

Tidak ada perubahan skema maupun `.env`. Nama paket dan image tetap
`autocrate-upcloud`; hanya tampilan yang berganti nama menjadi PiuVps.

## [1.2.1] — 2026-12-02

Tiga keluhan setelah v1.2.0 dipasang di VPS. Dua di antaranya bug, satu soal
cache — semuanya sudah diperbaiki.

### Diperbaiki

- **Tampilan dashboard terlihat "jelek"/setengah jadi.** CSS disajikan dengan
  `Cache-Control: public, max-age=3600` dan URL-nya tidak berubah antar-rilis,
  sehingga browser memakai **CSS lama** dari v1.1.2 untuk HTML baru v1.2.0 —
  panel baru tanpa gaya, formulir lama tetap dua kolom sempit. URL aset kini
  memuat versi aplikasi (`app.css?v=1.2.1`), jadi setiap rilis otomatis
  membatalkan cache.
- **Pesan bot "Tidak berhasil / Sumber daya tidak ditemukan" tanpa jalan
  keluar.** Terjadi bila tombol pada pesan lama ditekan setelah VPS-nya dihapus
  (mis. dibuat di dashboard, dihapus di UpCloud Hub, atau tombol lama masih
  tersisa). Kini: "VPS itu sudah tidak ada", penjelasan bahwa pesannya sudah
  lama, **plus daftar VPS terbaru** dengan tombol yang bisa langsung dipakai.
  Berlaku untuk aksi daya dan hapus.

### Diubah

- **Formulir Tambah akun dirapikan**: kartu dengan judul dan penjelasan,
  dikelompokkan menjadi **Identitas / Token API / Batas (opsional) / Status**,
  kolom lebih lebar, placeholder contoh, tombol Batal, dan satu kolom penuh di
  layar sempit.

## [1.2.2] — 2026-12-02

Formulir "Tambah akun" dirapikan sampai layak dipakai sehari-hari. Akar
masalahnya bukan selera, tetapi **tiga kelas CSS yang tidak punya aturan**.

### Diperbaiki

- **`.field-hint`, `.field-error`, dan `.check` tidak punya satu pun aturan
  CSS**, dan kolom isian tidak memakai kelas `.input`. Akibatnya label,
  petunjuk, dan isi kolom tampil berukuran sama dan berdesakan — formulir
  terlihat seperti dokumen polos, bukan panel. Kini: label tebal,
  petunjuk 12px berwarna redup, galat merah, kolom dengan tinggi/border/fokus
  baku, serta placeholder abu-abu.
- **Label checkbox tampil biru bergaris bawah** karena mewarisi gaya tautan.
  Sekarang kotak centang berbentuk kartu pilihan dengan latar aksen saat aktif.
- **Formulir berada di bawah tabel kosong**, padahal itu satu-satunya aksi yang
  berguna saat belum ada akun. Kini formulir tampil lebih dulu, lalu daftar.

### Ditambahkan

- Tombol **Tampilkan / Sembunyikan** pada kolom token (progresif: tanpa JS
  kolom tetap tersembunyi), dengan ikon mata dan `aria-pressed`.
- Judul panel dengan penjelasan bertumpuk + tautan langsung ke
  UpCloud Hub → API access.

### Tes

- `tests/web/test_form_gaya.py` (4 tes): memastikan setiap kelas yang dipakai
  template punya aturan CSS, setiap kolom memakai `.input`, label checkbox tidak
  mewarisi warna tautan, dan formulir berada di atas daftar. **Keempatnya gagal
  pada kode sebelum perbaikan ini.**
- **599 passed, 1 skipped**, ruff bersih.

## [1.2.3] — 2026-12-02

**Membuat VPS gagal dari bot** dengan pesan "Sumber daya tidak ditemukan di
UpCloud. Kemungkinan sudah dihapus." Padahal tidak ada VPS yang bisa "sudah
dihapus" saat membuat. Tiga bug, semuanya di kode aplikasi.

### Diperbaiki

- **Template OS ditawarkan lintas zona.** Payload pembuatan mengirim UUID
  template, dan UpCloud menjawab **404** bila template itu tidak tersedia di
  zona yang dipilih. `Template.zone` kini disimpan, dan `list_templates(zone=…)`
  menyaring daftar — di bot maupun di formulir dashboard.
- **Pesan 404 saat membuat server tidak membawa konteks.** Sekarang menyebut
  langkah, zona, plan, dan template yang dikirim, plus saran konkret — bukan
  lagi menyuruh memuat ulang daftar VPS.
- **Wizard meminta template sebelum zona dipilih.** `/create` hanya memuat zone
  dan plan di langkah pertama; template dimuat setelah zona ditentukan.

### Catatan

Bila setelah update masih muncul 404, pesannya kini menyebut zona + plan +
template sehingga penyebabnya bisa ditunjuk langsung (mis. plan tidak tersedia
di zona itu, atau token tidak punya akses ke zona tersebut).

## [1.2.4] — 2026-12-02

Laporan lanjutan: pesan "Sumber daya tidak ditemukan… kemungkinan sudah
dihapus" **masih** muncul saat membuat VPS. Pesan lama itu menyembunyikan
penyebabnya, jadi dua hal diperbaiki sekaligus: pesannya, dan alurnya.

### Diperbaiki

- **VPS yang sudah tercipta tidak lagi dilaporkan gagal.** `wait_for_state`
  dulu langsung menyerah pada 404 pertama saat polling status, padahal server
  baru sering belum terbaca beberapa detik setelah `202 Accepted`. Sekarang 404
  ditoleransi sampai batas waktu; bila VPS ternyata ada, bot mengirim "VPS
  sebenarnya sudah jadi" beserta UUID, zone, plan, status, dan IP — bukan
  menyuruh membuat ulang.
- **404 menyebut objek yang hilang**, dari `error_code` UpCloud:
  `SERVER_NOT_FOUND` → VPS, `STORAGE_NOT_FOUND` → storage/template,
  `ZONE_NOT_FOUND` → zone. Kalimat "kemungkinan sudah dihapus" tidak dipakai
  lagi; ada tes yang mengunci ini.
- **Penolakan kuota menyebut angka nyata** (VPS aktif vs `MAX_SERVERS`),
  bukan "muat ulang daftar VPS".

### Ditambahkan

- **`/diagnosa`** — memeriksa API yang sama dengan wizard: jumlah zone, plan,
  template, keterbacaan data harga, zone tanpa data harga, dan sebaran template
  per zone. Dipakai untuk menunjuk penyebab kegagalan tanpa membaca log.

## [1.2.5] — 2026-12-02

Pesan galat berbunyi **"UpCloud tidak menemukan NOT\_FOUND (404)."** — muncul
bahkan untuk `/list`. Karena `/list` tidak memakai zone/plan/template,
kegagalannya bukan soal pilihan wizard: hampir semua panggilan API yang 404.

### Diperbaiki

- **Kode galat generik tidak lagi di-echo.** Bug v1.2.4 menerjemahkan kode yang
  tidak dikenal menjadi dirinya sendiri, jadi `NOT_FOUND` tampil sebagai
  "tidak menemukan NOT_FOUND". Sekarang dijelaskan bahwa kode generik biasanya
  berarti jalur API atau token, bukan pilihan zone/OS.
- **Setiap galat membawa endpoint + cuplikan jawaban UpCloud** (mis.
  `Endpoint: /server. Jawaban UpCloud: 404 page not found`). Ini membedakan 404
  dari API dengan 404 dari gateway/proxy — penanganannya berbeda. Body dipotong
  160 karakter dan disembunyikan bila memuat kata "token".

### Diubah

- **`/diagnosa` memanggil tiap endpoint satu per satu** (akun, zone, plan,
  template, harga, daftar VPS) dan melaporkan OK/GAGAL beserta jalur dan
  jawabannya. Sebelumnya memakai cache service sehingga kegagalan hanya tampil
  sebagai satu pesan generik. `/server` kosong tidak dianggap gagal.

## [1.2.6] — 2026-12-02

**Penyebab sebenarnya pembuatan VPS selalu gagal** akhirnya ditemukan lewat
`/diagnosa`: `GET /zone` dan `GET /plan` menjawab **404 `NOT_FOUND`**.

### Diperbaiki

- **`limit`/`offset` tidak lagi dikirim ke endpoint yang tidak mendukungnya.**
  `iter_all_pages()` dulu menambahkan kedua parameter itu ke **semua** endpoint
  daftar. Paginasi hanya didokumentasikan untuk `GET /server`; UpCloud menjawab
  404 untuk parameter asing pada `/zone`, `/plan`, dan `/storage`. Karena zone
  dan plan gagal dimuat, wizard tidak punya pilihan zona dan setiap percobaan
  membuat VPS berakhir galat. Parameter baru `paginated=True` dipakai hanya
  untuk `/server`.

### Catatan

Tiga rilis sebelumnya (1.2.3–1.2.5) memperbaiki **pesan** dan **penanganan**
404, bukan sumbernya. `/diagnosa` yang ditambahkan di 1.2.5-lah yang berhasil
menunjuk endpoint penyebabnya.

## [1.3.0] — 2026-12-02

Setelah `limit`/`offset` dihentikan untuk `/zone` dan `/plan` (1.2.6),
`/diagnosa` hijau: Zone 15, Plan 190, Template 44, harga & daftar VPS terbaca.
Angka 190 plan memunculkan masalah kegunaan yang harus dibereskan agar
pemilihan plan tidak menjadi sumber kesalahan baru.

### Ditambahkan

- **Pencarian plan** di wizard (`Cari plan…`). Menerima nama (`2xCPU-4GB`),
  ukuran memori (`4gb`), atau jumlah core (`8core`, `2xcpu`). Diperlukan karena
  190 plan × 6 per halaman berarti 32 halaman tombol.

### Diperbaiki

- **Nama plan tidak lagi disingkat.** Sebelumnya `CLOUDNATIVE-2xCPU-8GB`
  tampil sebagai `CLOUDNATIVEx 8GB`; dengan 190 plan, singkatan seperti itu
  membuat pengguna memilih plan yang salah. Label kini memakai nama utuh, dan
  menambahkan memori hanya bila belum tercantum di nama.

## [1.4.0] — 2026-12-02

Pembuatan VPS kini sampai ke UpCloud, tetapi zona yang dipilih ditolak:
`403 ZONE_FORBIDDEN_IN_TRIAL` ("The zone sg-sin1 is not available during
trial"). Bot menampilkannya sebagai **"Token API tidak punya izin"** — keliru,
karena tokennya benar.

### Ditambahkan

- **`/diagnosa` menampilkan mode trial** dan daftar zone yang bisa dipakai,
  plus berapa zone disembunyikan karena trial.

### Diperbaiki

- **403 zona-trial punya pesan sendiri.** Menyebut zone-nya (diambil dari
  `error_message` UpCloud), menjelaskan batas akun trial, dan menegaskan bahwa
  ini bukan masalah token. 403 lain tetap memakai pesan token.
- **Zone yang tidak boleh untuk trial tidak lagi ditawarkan.** `Zone` menyimpan
  `trial_allowed` (field `TrialAllowed` pada SDK resmi UpCloud);
  `service.zona_boleh_dipakai()` menyaring zona sesuai status akun, dipakai
  wizard bot dan formulir dashboard. Bila API tidak mengirim `trial_allowed`,
  zona tetap ditawarkan — bot tidak menebak.

## [1.5.0] — 2026-12-02

Skrinsot konsol UpCloud menunjukkan zona yang tersedia untuk akun trial:
**au-syd1, pl-waw1, uk-lon1, us-chi1, us-sjo1** (de-fra1 tampak nonaktif) —
berbeda dari daftar yang disebut di 1.4.0. Field `trial_allowed` pada `/zone`
ternyata tidak cukup untuk memastikannya, jadi bot kini **membuktikan** zona
mana yang diizinkan.

### Ditambahkan

- **`/ujizona ya`** — mengirim satu permintaan `POST /server` per zona dengan
  UUID storage yang sengaja tidak ada. Zona yang diizinkan menjawab
  `404 STORAGE_NOT_FOUND`; zona terlarang menjawab `403 ZONE_FORBIDDEN_IN_TRIAL`.
  **Tidak ada VPS yang terbuat.** Hasilnya dikelompokkan: boleh / ditolak /
  tidak bisa disimpulkan.

### Diperbaiki

- **Zone yang ditolak tidak ditawarkan lagi.** Penolakan nyata dari UpCloud
  dicatat di cache dan disaring dari daftar wizard (bot & dashboard) sampai data
  referensi dimuat ulang.
- **Wizard tidak buntu saat zona ditolak.** Bot menjelaskan sebabnya, mencatat
  zona itu, lalu langsung mengirim menu pilih zone yang sudah disaring.
- `/diagnosa` mengarahkan ke `/ujizona ya` bila ada zone yang disembunyikan.

## [1.0.0] — 2026-12-02

Rilis pertama yang dinyatakan stabil. Satu image untuk dashboard web + bot
Telegram, dengan dukungan **multi-akun UpCloud**.

### Ditambahkan

- **Dashboard web**: daftar VPS (cari, filter status, sortir, paginasi), wizard
  buat VPS satu halaman (zone → plan → OS → storage → hostname → SSH/password),
  progres pembuatan per tahap, detail server (start/stop/restart, hapus dengan
  konfirmasi hostname), CRUD preset, log aktivitas, pengaturan.
- **Kapasitas, bukan saldo**: halaman buat VPS menampilkan "maksimal N VPS lagi"
  per spesifikasi dari sisa kuota core/memori/storage dan `MAX_SERVERS`.
  **Nominal kredit tidak pernah ditampilkan**; bila saldo di bawah
  `MIN_CREDITS_REQUIRED`, yang muncul hanya alasannya.
- **Bot Telegram**: `/start`, `/create`, `/list`, `/balance`, `/presets`,
  `/akun`, `/help`; konfirmasi hapus dua langkah (ketik hostname); password awal
  ditampilkan sekali.
- **Multi-akun** (Tahap 1–6 rencana, lihat `docs/MULTI-ACCOUNT-PLAN.md`):
  - Tabel `upcloud_accounts`; token akun dienkripsi Fernet dengan
    `ACCOUNTS_ENCRYPTION_KEY` terpisah dari `SESSION_SECRET`.
  - Rute per akun `/a/{slug}/…`; URL lama dialihkan 307 ke akun bawaan.
  - Slug akun hanya dari URL (bukan cookie/sesi), sehingga dua tab untuk dua
    akun tidak saling menimpa.
  - Halaman `/accounts`: tambah, ubah, uji token, jadikan bawaan,
    aktif/nonaktif, hapus. Token hanya masuk, tidak pernah dikirim balik.
  - Batas per akun (`MAX_SERVERS`, `MIN_CREDITS_REQUIRED`, `MAX_MONTHLY_COST`)
    dengan nilai global sebagai batas atas; `DRY_RUN=true` global selalu menang.
  - Bot: `/akun` + pilihan akun per chat (`bot_sessions.account_id`); log,
    atribusi pembuat, idempotensi, dan preset mengikuti akun aktif.
  - Log lintas akun: `?akun=semua` dengan penanda akun di setiap baris.
- **CLI**: `hash-password`, `gen-secret`, `version`, `check-config`, `db-init`,
  `account-add` (termasuk `--from-env`, `--min-credits`, `--max-monthly-cost`),
  `account-list`, `account-check`, `account-remove`. Token hanya dari stdin/TTY,
  tidak pernah lewat argumen.
- **Migrasi otomatis**: skema v1 → v2 idempoten dengan backup otomatis
  `pre-v1-<waktu>.db`. Jalan juga pada database kosong (v0 → v2).
- **Operasional**: `/healthz`, `/readyz`, Dockerfile multi-stage non-root,
  `docker-compose.yml` (profil `bot`), unit systemd, healthcheck container.
- **Dokumentasi**: `docs/MULTI-ACCOUNT-PLAN.md`, `docs/UPGRADE-MULTI-AKUN.md`
  (panduan upgrade dengan checklist 17 butir), `docs/LAPORAN-UJI-TAHAP-1-2.md`,
  `docs/INSTALL-UBUNTU.md`, `docs/TROUBLESHOOTING.md`, `docs/UPCLOUD-API.md`.

### Diperbaiki — 24 bug yang ditemukan lewat audit dan uji menyeluruh

Kritis:

- **Proteksi klik-ganda mati total.** `idempotency_keys` ber-primary key
  gabungan `(account_id, key)` tetapi repository memakai `session.get(Model, key)`
  → `InvalidRequestError` ditelan `except`, kunci tidak pernah diklaim.
- **Job bisa dibuka dari akun lain.** `WebFlowStore.owned_by()` hanya memeriksa
  aktor, bukan akun; `GET /a/produksi/servers/jobs/{key milik lab}` mengembalikan
  200 beserta hostname VPS akun lab.
- **Halaman Pengaturan menampilkan nominal saldo** ("Saldo kredit USD 42,50"),
  bertentangan dengan keputusan produk. Diganti status kemampuan tanpa angka.

Isolasi antar akun:

- Redirect keluar prefiks akun; logout berprefiks 404; `?preset=` lintas akun;
  log lintas akun; `account_id` tidak tertulis saat log; slug dibaca dari sesi;
  preferensi form lintas akun; atribusi pembuat lintas akun (`get_created_server`
  tanpa `account_id`); kunci idempotensi lintas akun mengalihkan POST ke job
  akun lain.
- **Form preset menyimpan ke akun bawaan** karena `action` ditulis harfiah
  `/presets` (tanpa `url_for`).

Data dan tampilan:

- **Satuan kuota storage salah**: `resource_limits.storage_total` dari API
  satuannya **MiB**, dibaca sebagai GB (50 GiB tampil "51200 GB") sehingga batas
  storage praktis tidak pernah membatasi.
- `POST /presets/new` diserap rute `/presets/{preset_id}` → 422 JSON di aplikasi
  HTML; ditambahkan rute jaring pengaman.
- Checkbox `Form("on")` membuat akun tidak bisa dinonaktifkan.
- `asyncio.Lock` tidak sah lintas thread → `threading.Lock`.
- Registry membuat client HTTP sungguhan di tes; `require_account` async dipanggil
  tanpa `await`; `/accounts` ikut teralihkan; `/a/{slug}` asing jatuh ke akun
  bawaan; middleware akun berjalan di luar `SessionMiddleware`.

Konfigurasi dan startup:

- `ACCOUNTS_ENCRYPTION_KEY` kosong, kurang dari 32 karakter, atau **sama dengan
  `SESSION_SECRET`** tidak dilaporkan saat startup; kini ketiganya ditolak dengan
  pesan jelas.
- `ActivityMiddleware` **tidak pernah didaftarkan** sehingga log `bot_error` tidak
  pernah tertulis; kini terpasang dan menyertakan `account_id`.
- Mode tunggal menampilkan menu Akun yang tidak berpengaruh.

### Keputusan produk yang dikunci di rilis ini

- Saldo tidak ditampilkan sebagai nominal; yang tampil hanya kemampuan.
- Kuota core/memori hanya dihitung dari VPS **berjalan** (`started`,
  `maintenance`); VPS `stopped`/`error` tidak memakai kuota tetapi tetap memakai
  slot `MAX_SERVERS`.

### Ditambahkan setelah 1.0.0 (belum dirilis)

- **`/metrics` Prometheus** (`app/core/metrics.py`): jumlah request per path
  berpola + status, histogram latensi, aksi domain per hasil, durasi aksi
  UpCloud, jumlah VPS per akun, dan `build_info` (versi/mode). Endpoint hanya
  didaftarkan bila `METRICS_ENABLED=true` **dan** `METRICS_TOKEN` terisi;
  tanpa token hasilnya 404. Pengaman: `Authorization: Bearer <token>` atau
  `?token=`. Label tidak memuat hostname, IP, nama akun, atau nominal uang.
- **Dependabot** (`.github/dependabot.yml`): pip mingguan (patch+minor
  digabung), GitHub Actions dan image Docker bulanan.
- `scripts/mock_upcloud_api.py`: API UpCloud palsu untuk pratinjau UI lokal.
- Perintah CLI `version`.
- **`scripts/bump_version.py`**: naikkan versi di `pyproject.toml` dan
  `app/__init__.py` sekaligus, plus kerangka bagian baru di CHANGELOG.
- **`docs/RILIS.md`**: prosedur rilis lengkap (bump → changelog → tag →
  verifikasi), termasuk cara membatalkan tag yang salah.
- **Job CI `audit`**: `pip-audit` atas `requirements.txt` di setiap PR.
- LICENSE MIT, `pyproject.toml` sebagai sumber versi, workflow rilis
  (`release.yml`): tag `v*` → verifikasi → image GHCR multi-arch → GitHub Release.

### Diperbaiki setelah 1.0.0

- `/metrics` dialihkan 307 ke prefiks akun oleh middleware multi-akun sebelum
  rute sempat berjalan; kini terdaftar sebagai path publik.
- `/healthz` melaporkan `"version": "7"` (nomor tahap pengembangan) alih-alih
  versi rilis.
- **5 dependensi dengan celah keamanan** (audit 2026-12-02): `cryptography`
  44.0.0 (12 celah, termasuk pada pustaka yang mengenkripsi token akun),
  `python-multipart` 0.0.20 (12), `aiohttp` 3.11.18 (83), `starlette` 0.41.3
  (14), `jinja2` 3.1.5 (2), `pydantic-settings` 2.13.0 (1). Semua dinaikkan ke
  versi perbaikan; `pip-audit -r requirements.txt` kini **"No known
  vulnerabilities found"**.
- `aiogram` 3.34.0 tidak dapat di-import di Python 3.11 (`TypeError:
  unhashable type: 'FailFast'`); dipin ke 3.29.1 yang masih mendukung 3.11 dan
  mengizinkan `aiohttp` 3.14.x yang aman.

### Batasan yang diketahui

- Uji ke API UpCloud **sungguhan** belum dijalankan; semua tes memakai API palsu.
  Prosedur aman (hanya `GET`) ada di `docs/LIVE-TEST.md`.
- Cloudflare/anti-bot pada UpCloud belum diuji dari jaringan nyata.
- Pilihan `?akun=semua` di halaman Log sengaja tidak diingat antar kunjungan.

[1.0.0]: https://github.com/iyudhistira484-maker/autocrate-upcloud/releases/tag/v1.0.0
