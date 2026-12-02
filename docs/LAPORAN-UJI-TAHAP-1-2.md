# Laporan uji menyeluruh Tahap 1–2 (multi-akun)

Tanggal: 29 November 2026
Cabang: `arena/a2a71ec3-autocrate-upcloud`
Commit yang diuji: `3648daf` (di atas `25722b2`)
Metode: aplikasi nyata dijalankan lokal (uvicorn + SQLite) melawan **mock UpCloud
API 1.3** dua token, bukan hanya `TestClient`. Setiap temuan dibuktikan lewat
permintaan HTTP nyata, lalu ditutup dengan tes regresi.

---

## 1. Ringkasan

| Aspek | Hasil |
| --- | --- |
| `pytest tests` | **500 lulus, 1 dilewati** (integrasi live UpCloud tanpa token) |
| Ruff | bersih |
| Cakupan | 86% |
| CI (PR #4) | ✓ pytest + ruff, ✓ build image + probe container, ✓ validasi berkas deploy (run `46271748628`) |
| Bug ditemukan & diperbaiki gelombang 2 | **8** (1 kritis) |
| Bug ditemukan & diperbaiki gelombang 1 | 8 (commit `25722b2`) |
| Rute diperiksa | 51 rute (26 berprefiks akun, 24 legacy, `/healthz`, `/readyz`) |

Kesimpulan: seluruh permukaan Tahap 1–2 sudah diuji — halaman, aksi tulis,
pipeline/job, migrasi, CLI, webhook, dan perilaku salah pakai. Yang tersisa saat
laporan ini ditulis bukan bug, melainkan **satu keputusan produk** (lihat §5,
sudah diputuskan) dan tahap lanjutan yang belum diminta (kini sudah selesai —
lihat `docs/MULTI-ACCOUNT-PLAN.md` §9–§11).

---

## 2. Yang diuji dan hasilnya

### 2.1 Isolasi akun — permukaan halaman
Dua akun uji (`lab`, `produksi`) + satu akun kosong (`sisa`) + sesi anonim.

- Daftar VPS, preset, log, setelan per akun → **tidak saling terlihat**.
- `?preset=<id>` milik akun lain → diabaikan, tidak membocorkan isi preset.
- `/a/{slug}/presets/{id}/edit|delete` lintas akun → 303 + pesan, **data tidak
  berubah** (diperiksa ulang setelah POST).
- Preferensi (zone/plan/template/storage) tersimpan per akun; menyimpan
  preferensi produksi tidak mengubah preferensi lab.
- Slug tak dikenal & akun nonaktif → **404 HTML**, tidak jatuh ke akun bawaan.
- URL lama tanpa prefiks → **307** ke akun bawaan (query dipertahankan).
- 12 halaman akun diperiksa: **tidak ada nominal saldo** di HTML mana pun.

### 2.2 Isolasi akun — pipeline/job (**bug baru, kritis**)
Ini area yang belum tersentuh audit sebelumnya.

| Uji | Sebelum | Sesudah |
| --- | --- | --- |
| `GET /a/produksi/servers/jobs/{key milik lab}` | **200, hostname akun lab bocor** | 303 + pesan, tanpa data |
| `GET .../jobs/{key}/status` lintas akun | 200 (tidak membocorkan isi) | 200 dengan “Proses tidak ditemukan” |
| Kirim ulang `idempotency_key` milik lab dari akun produksi | **303 ke job akun lab** | 303 ke **job baru** di produksi |
| Password sekali-pakai lintas akun | bisa terambil | ditolak |

Akar masalah: `WebFlowStore.owned_by()` hanya membandingkan aktor. Dengan
multi-akun, aktor yang sama (admin) bekerja untuk banyak akun, sehingga
kepemilikan job harus diperiksa per akun.

### 2.3 Isolasi akun — aksi tulis pada VPS
POST `/a/produksi/servers/{uuid milik lab}/power` dan `/delete` → 303 dengan
pesan; VPS lab **tetap berjalan** dan tetap muncul di akun lab. Tidak ada aksi
lintas akun yang berhasil.

### 2.4 Konkurensi & idempotensi
8 POST paralel dengan satu cookie sesi dan satu token form (csrf/form_id/
idempotency_key sama) → 8×303 ke lokasi job yang sama, **satu** job, **satu**
VPS. Tidak ada duplikasi VPS maupun baris `created_servers`.

### 2.5 Migrasi database
Salinan DB berskema v1 (kolom `account_id` dibuang, tabel `upcloud_accounts`
dihapus, `schema_version='1'`) → `db-init`:

- skema naik ke 2, backup `pre-v1-*.db` dibuat otomatis;
- 1 baris preset lama utuh dan mendapat `account_id` bawaan;
- primary key idempotensi menjadi `(account_id, key)`;
- aplikasi berjalan normal di atas DB hasil migrasi: login 303, `/accounts` 200,
  `/healthz` versi skema 7, `/readyz` ready, preset lama tampil.

### 2.6 Halaman error, input aneh, dan kegagalan API
- `GET /a/lab/tidak-ada`, `/a/{slug asing}/`, `/static/tidakada.css` → **404 HTML**
  dengan judul yang benar (bukan JSON, bukan 500).
- Anonim membuka halaman terproteksi → **303 ke `/login?next=…`** (bukan 404).
- Input aneh tanpa 500: `?page=-5`, `?page=999999`, `?sort=ngawur`,
  `?status=ngawur`, `?zone=ngawur`, `?days=-1`, `?q=<tak ada hasil>`,
  `/servers/jobs/%20`, `/presets/99999/edit`.
- Mock UpCloud dipaksa **401** dan **500**: semua halaman inti tetap 200 dengan
  pesan/peringatan yang bisa dibaca, bukan 500.
- Body 3 MB ke `/settings` ditangani tanpa error server.

### 2.7 Template & escaping
- Ke-16 template **ter-compile** dengan filter asli (`currency`, `dt`, `memory`,
  `duration`) — pemeriksaan awal saya sempat gagal karena harness belum
  mendaftarkan filter, bukan bug aplikasi.
- Satu-satunya `|safe` ada pada parameter makro `confirm_dialog(extra_fields)`
  yang tidak pernah diisi data pengguna.
- Label akun berisi `<script>` ter-escape (`&lt;script&gt;`) di `/accounts`
  maupun pemilih akun.

### 2.8 Webhook Telegram (aplikasi nyata)
`TELEGRAM_WEBHOOK_PATH=/tg/rahasia-uji`, secret `secret-uji-123`:

| Kasus | Status |
| --- | --- |
| path salah | 404 |
| tanpa secret / secret salah | 403 |
| body bukan JSON | 400 |
| Update valid tapi tidak dikenali | 200 |
| `/help` saat `api.telegram.org` tak terjangkau | 200 (exception dicatat, bukan 500) |

Catatan: `set_webhook` gagal karena sandbox tidak punya internet; itu bukan
cacat kode. Perilaku bot diverifikasi lewat `tests/bot` (**60 tes**).

### 2.9 CLI
`check-config`, `account-list`, `account-add`, `account-check`,
`account-remove`, `gen-secret`, `hash-password`, `db-init` — termasuk jalur
error (slug duplikat, slug kosong, slug tak sah, akun tidak ditemukan, hapus
akun terakhir) memberi pesan benar dan tidak membocorkan nilai rahasia.

### 2.10 Docker
Sandbox ini tidak punya biner `docker`, jadi build lokal tidak bisa dijalankan.
Sebagai gantinya: Dockerfile dan `docker-compose.yml` diperiksa statis (non-root,
healthcheck, volume `/data`, `--workers 1` sesuai `WebFlowStore` di memori,
`.env*`/`*.db` di `.dockerignore`), **dan CI menjalankan job “build image +
probe container” yang lulus** pada commit yang sama. Build Docker karena itu
terbukti, hanya tidak di mesin ini.

---

## 3. Bug gelombang 2 (semua sudah diperbaiki + tes regresi)

1. **Kritis — job bisa dibuka dari akun lain.** `owned_by()`/`take_password()`
   mengabaikan `account_id`; hostname VPS akun lain tampil di halaman job.
2. **Kunci idempotensi lintas akun** mengalihkan POST ke job akun lain.
3. **Nominal saldo masih tampil** di `/settings` (“Saldo kredit USD 42,50”) dan
   bot `/balance`, melanggar keputusan “saldo tidak ditampilkan”. Kini hanya
   status kemampuan: “Cukup untuk pembuatan VPS” / “di bawah ambang minimum”.
4. **Satuan kuota storage salah.** `resource_limits.storage_total` satuannya
   **MiB**, dibaca sebagai GB → 50 GiB tampil “51200 GB” dan batas storage
   praktis tak pernah membatasi (perhitungan kapasitas jadi terlalu optimistis).
   Kini dikonversi MiB → GiB di `compute_capacity` dan `/settings`.
5. **Form preset menyimpan ke akun bawaan.** `action` ditulis harfiah
   `/presets` (tanpa `url_for`), sehingga menyimpan dari `/a/lab/presets/new`
   menulis ke akun default.
6. **`POST /presets/new` → 422 JSON.** Path diserap rute `/presets/{preset_id}`.
   Ditambahkan rute jaring pengaman (303 + pesan).
7. **Atribusi pembuat lintas akun.** `get_created_server()` hanya memakai
   `uuid`; detail server akun B bisa menampilkan pembuat dari akun A.
8. **`ACCOUNTS_ENCRYPTION_KEY` tidak divalidasi.** Kosong, < 32 karakter, atau
   **sama dengan `SESSION_SECRET`** semuanya lolos `startup_problems()` — yang
   terakhir langsung bertentangan dengan keputusan opsi B.

---

## 4. Bug gelombang 1 (commit `25722b2`, untuk kelengkapan)

Redirect keluar prefiks; logout berprefiks 404; `?preset=` lintas akun; log
lintas akun; `account_id` tak tertulis saat log; slug dibaca dari sesi;
**idempotensi `session.get(IdempotencyKey, key)` → `InvalidRequestError`
tertelan** (proteksi klik-ganda mati total); mode tunggal menampilkan menu Akun.

---

## 5. Keputusan kapasitas VPS `stopped` (sudah diputuskan & dikerjakan)

Sebelumnya `compute_capacity` menghitung VPS **`stopped`** sebagai pemakai kuota
core/memori: dua VPS `stopped` (2 core + 4 GiB) membuat kuota 2 vCPU terbaca
habis. **Keputusan: hanya VPS berjalan yang memakai kuota.**

Implementasi (`app/upcloud/models.py`, `app/upcloud/capacity.py`):

| Status | `is_active` (slot `MAX_SERVERS`) | `consumes_quota` (core/memori) |
| --- | --- | --- |
| `started`, `maintenance` | ya | **ya** |
| `stopped`, `error` | ya | tidak |
| `pending_delete` | tidak | tidak |

Jadi VPS yang dimatikan tetap memakan slot `MAX_SERVERS` (VPS-nya masih ada),
tetapi tidak lagi mengurangi sisa kuota untuk membuat VPS baru. Perilaku ini
dikunci tes `test_vps_stopped_tidak_memakai_kuota_tapi_tetap_memakai_slot`.

Risiko yang diterima: bila pemahaman soal kuota UpCloud keliru, UpCloud bisa
menolak pembuatan dengan `SERVER_CORE_LIMIT_REACHED` / `SERVER_MEMORY_LIMIT_REACHED`.
Precheck tetap berjalan di dalam job dan pesan galat UpCloud diteruskan ke
pengguna, jadi kegagalan seperti itu terlihat jelas, bukan senyap.

## 6. Sisa pekerjaan saat laporan ini ditulis — sekarang sudah selesai

Ketiga butir di bawah dulu tercatat sebagai pekerjaan berikutnya. Semuanya sudah
dikerjakan dan ada di `main`; bagian ini dipertahankan sebagai riwayat.

- ~~Pemilih akun + `account_id` di bot Telegram~~ → Tahap 4
  (`docs/MULTI-ACCOUNT-PLAN.md` §9, PR #5).
- ~~Halaman Log lintas akun~~ → Tahap 5 (`docs/MULTI-ACCOUNT-PLAN.md` §10, PR #6).
- ~~Panduan upgrade untuk instalasi yang sudah berjalan~~ → Tahap 6
  (`docs/UPGRADE-MULTI-AKUN.md`, PR #6).

---

## 7. Berkas yang berubah pada gelombang 2

```
README.md                                  jumlah test 500
app/bot/texts.py                           /balance tanpa nominal saldo
app/core/config.py                         validasi ACCOUNTS_ENCRYPTION_KEY
app/db/repository.py                       get_created_server(account_id)
app/upcloud/capacity.py                    storage_total MiB -> GiB
app/web/pipeline.py                        owned_by/take_password(account_id)
app/web/routes/presets.py                  rute jaring pengaman POST /presets/new
app/web/routes/servers.py                  job & atribusi dibatasi akun
app/web/routes/settings.py                 tampilan batas storage dalam GB
app/web/templates/pages/preset_form.html   action lewat url_for
app/web/templates/pages/settings.html      saldo -> status kemampuan
docs/MULTI-ACCOUNT-PLAN.md                 §8 gelombang 2
tests/…                                    12 tes regresi baru
```
