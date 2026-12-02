# Panduan upgrade ke multi-akun

Untuk instalasi yang **sudah berjalan** (satu akun dari `.env`) dan ingin
memakai multi-akun tanpa kehilangan data. Panduan ini sudah diuji pada database
v1 berisi preset dan log.

Diperkirakan 10–15 menit. Tidak ada downtime wajib: aplikasi lama tetap jalan
sampai container diganti.

---

## 0. Yang berubah

| Sebelum | Sesudah |
| --- | --- |
| Satu akun dari `UPCLOUD_API_TOKEN` di `.env` | Banyak akun di database, token terenkripsi |
| `https://panel.contoh.com/` | `https://panel.contoh.com/a/produksi/` (URL lama dialihkan) |
| Skema database v1 | Skema v2 (kolom `account_id`, tabel `upcloud_accounts`) |
| — | `ACCOUNTS_ENCRYPTION_KEY` wajib bila multi-akun aktif |

**URL lama tetap berfungsi.** `GET /`, `/servers`, `/presets`, `/logs`,
`/settings` dialihkan **307** ke `/a/{slug-bawaan}/…`, query string dipertahankan.
Bookmark tidak perlu diubah.

---

## 1. Sebelum mulai (3 menit)

### 1.1 Catat keadaan sekarang

```bash
curl -s http://127.0.0.1:8000/healthz   # catat "version"
curl -s http://127.0.0.1:8000/readyz    # harus "status":"ready"
docker compose ps                        # atau: systemctl status autocrate
```

### 1.2 Backup database (wajib)

SQLite memakai mode WAL, jadi **salin dengan `.backup`**, bukan `cp`:

```bash
# Docker
docker compose exec web python - <<'PY'
import sqlite3, pathlib
src = sqlite3.connect("/data/autocrate.db")
dst = sqlite3.connect("/data/autocrate-pre-upgrade.db")
src.backup(dst)
dst.close(); src.close()
print("backup:", pathlib.Path("/data/autocrate-pre-upgrade.db").stat().st_size, "byte")
PY
docker compose cp web:/data/autocrate-pre-upgrade.db ./autocrate-pre-upgrade.db

# Tanpa Docker
sqlite3 /var/lib/autocrate/autocrate.db ".backup '/var/backups/autocrate-pre-upgrade.db'"
```

Simpan berkas itu **di luar** volume Docker/daemon. Migrasi juga membuat backup
otomatis (`pre-v1-<waktu>.db`) di folder yang sama dengan database, tetapi
backup Anda sendiri adalah jaring pengaman bila folder volume hilang.

### 1.3 Siapkan kunci enkripsi

```bash
python -m app.core.cli gen-secret      # atau: docker compose exec web python -m app.core.cli gen-secret
```

Salin hasilnya ke `.env` sebagai **`ACCOUNTS_ENCRYPTION_KEY`**. Syarat:

- minimal 32 karakter,
- **berbeda** dari `SESSION_SECRET` (aplikasi menolak start bila sama).

Simpan kunci ini di tempat aman terpisah (password manager). Bila kunci hilang,
token akun tidak bisa didekripsi dan harus diisi ulang — datanya tidak hilang,
hanya token.

> Jangan mengubah `SESSION_SECRET` sekaligus. Semua sesi login akan keluar dan
> itu akan menyulitkan membedakan penyebab bila ada masalah.

### 1.4 Cadangkan `.env`

```bash
cp .env .env.bak-$(date +%Y%m%d)
```

---

## 2. Upgrade (5 menit)

### 2.1 Tarik versi baru

```bash
git fetch origin && git log --oneline -1 origin/main
git pull --ff-only origin main
```

### 2.2 Ubah `.env`

Tambahkan dua baris (nilai kunci dari langkah 1.3):

```dotenv
MULTI_ACCOUNT_ENABLED=true
ACCOUNTS_ENCRYPTION_KEY=<hasil gen-secret, >= 32 karakter, != SESSION_SECRET>
```

Biarkan `UPCLOUD_API_TOKEN` **apa adanya** untuk sekarang. Token itu tetap
dipakai selama migrasi belum selesai dan menjadi sumber akun pertama.

### 2.3 Migrasi database (sebelum aplikasi baru dijalankan)

Jalankan migrasi secara eksplisit agar hasilnya terlihat, bukan tersembunyi di
log startup:

```bash
# Docker
docker compose run --rm web python -m app.core.cli db-init

# Tanpa Docker
python -m app.core.cli db-init
```

Keluaran yang diharapkan:

```
Tabel siap di /data/autocrate.db
```

Di log akan terlihat migrasi v1 → v2 dan nama berkas backup `pre-v1-….db`.
Migrasi **idempoten**: menjalankannya dua kali tidak mengubah apa pun.

### 2.4 Nyalakan aplikasi baru

```bash
docker compose up -d --build
# atau: systemctl restart autocrate-web autocrate-bot
```

Perhatikan log startup:

```bash
docker compose logs web | tail -20
```

Cari baris:

```
dashboard siap (DRY_RUN=…, versi skema=2, multi_akun=True)
```

Bila tertulis `multi_akun=False` atau ada `ERROR` soal `ACCOUNTS_ENCRYPTION_KEY`,
berhenti dan lihat bagian 5.

### 2.5 Pindahkan token `.env` menjadi akun di database

Setelah multi-akun aktif, token `.env` **tidak lagi** dipakai sebagai akun.
Daftarkan akun pertama (token dibaca dari stdin, tidak pernah lewat argumen):

```bash
# Docker
docker compose exec web python -m app.core.cli account-add \
    --slug produksi --label "Produksi" --default --from-env

# Tanpa Docker
python -m app.core.cli account-add --slug produksi --label "Produksi" --default --from-env
```

`--from-env` mengambil isi `UPCLOUD_API_TOKEN` dari lingkungan; tanpa opsi itu
token diminta lewat prompt tersembunyi (tidak muncul di layar, tidak masuk
riwayat shell).

Verifikasi:

```bash
python -m app.core.cli account-list                 # akun tampil, tanpa token
python -m app.core.cli account-check produksi       # username + batas resource
```

### 2.6 Kunci akun bawaan

Akun pertama otomatis menjadi **akun bawaan** (`--default`), sehingga URL lama
mengarah ke sana. Bila lupa `--default`:

```bash
python -m app.core.cli account-list          # lihat kolom bawaan
```

Lalu jadikan bawaan lewat halaman **Akun** (`/accounts`) di dashboard.

### 2.7 (Opsional) Hapus token dari `.env`

Hanya **setelah** langkah 2.5 dan 2.6 terbukti benar:

```bash
UPCLOUD_API_TOKEN=
```

Sisakan baris kosong. Aplikasi tetap bisa start: token per akun ada di database.

---

## 3. Verifikasi (5 menit)

Centang satu per satu. Semua langkah hanya membaca; `DRY_RUN=true` membuat
pembuatan VPS tidak menyentuh UpCloud sungguhan.

| # | Periksa | Cara | Hasil yang benar |
| --- | --- | --- | --- |
| 1 | Proses hidup | `curl -s /healthz` | `"status":"ok"` |
| 2 | DB siap | `curl -s /readyz` | `"status":"ready"`, `"database":"ok"` |
| 3 | Skema v2 | `docker compose logs web \| grep skema` | `versi skema=2` |
| 4 | URL lama | buka `https://panel.contoh.com/` | pindah ke `/a/produksi/`, daftar VPS tampil |
| 5 | Data lama utuh | bandingkan jumlah preset & log | sama seperti sebelum upgrade |
| 6 | Preset lama | `/a/produksi/presets` | preset lama ada, bisa dipakai |
| 7 | Log lama | `/a/produksi/logs` | riwayat lama tetap ada |
| 8 | Pengaturan | `/a/produksi/settings` | zone/plan/template/storage sama seperti dulu |
| 9 | Akun | `/accounts` | akun `produksi` aktif, bertanda bawaan |
| 10 | Uji token | tombol **Uji** di `/accounts` | username UpCloud + batas resource tampil |
| 11 | Kapasitas | `/a/produksi/servers/new` | "Maksimal N VPS lagi" muncul, **tanpa nominal saldo** |
| 12 | Slug tak dikenal | buka `/a/ngawur/` | **404**, bukan daftar akun bawaan |
| 13 | Bot | `/start` di Telegram | menu; bila multi-akun, ada tombol **Akun** |
| 14 | Bot pilih akun | `/akun` → pilih akun | "Akun aktif sekarang: …" |
| 15 | Isolasi | `/a/produksi/logs` vs `/a/…/logs` | log akun lain tidak muncul (kecuali `?akun=semua`) |
| 16 | Log lintas akun | `/a/produksi/logs?akun=semua` | semua baris tampil + penanda akun di tiap baris |
| 17 | Buat VPS | `/a/produksi/servers/new`, buat 1 | job selesai; VPS hanya muncul di akun itu |

Bila semua cocok, upgrade selesai. Hapus `.env.bak-*` bila sudah yakin.

---

## 4. Menambah akun kedua

Dashboard: `/accounts` → **Tambah akun** (slug, label, token). Token hanya masuk,
tidak pernah dikirim balik ke browser.

CLI:

```bash
python -m app.core.cli account-add --slug lab --label "Lab"
```

Setiap akun punya URL sendiri `/a/<slug>/…`, preset sendiri, log sendiri, dan
batas sendiri (`--max-servers`, `--min-credits`, `--max-monthly-cost`). Nilai
global di `.env` tetap berlaku sebagai batas atas, dan `DRY_RUN=true` global
selalu menang.

---

## 5. Bila ada masalah

### `multi_akun=False` di log

`ACCOUNTS_ENCRYPTION_KEY` kosong, kurang dari 32 karakter, atau sama dengan
`SESSION_SECRET`. Periksa:

```bash
python -m app.core.cli check-config      # daftar masalah, tanpa mencetak rahasia
```

### Akun tidak muncul di `/accounts`

Token tidak bisa didekripsi (kunci berbeda dari saat akun dibuat). Gejalanya
pesan "kunci tidak cocok". Isi ulang token akun lewat `/accounts` → **Ubah**
dengan kunci yang sekarang.

### Semua halaman 404 setelah upgrade

Buka lewat `/a/{slug}/`. Untuk memastikan slug-nya:

```bash
python -m app.core.cli account-list
```

### Preset atau log lama hilang

Data lama masuk ke **akun bawaan** (`account_id = 1`). Cek apakah akun bawaan
sudah benar:

```bash
python -m app.core.cli account-list | grep -i bawaan
```

Bila akun bawaan salah, jadikan yang benar lewat `/accounts` (tombol **Jadikan
bawaan**), lalu buka `/a/{slug}/presets`.

### Ingin kembali ke versi lama

1. Hentikan aplikasi: `docker compose down`.
2. Kembalikan database: `docker compose cp ./autocrate-pre-upgrade.db web:/data/autocrate.db`
   (atau `sqlite3 … ".restore"`), hapus `-wal`/`-shm` sisa.
3. Kembalikan `.env` dari `cp .env.bak-*  .env`.
4. Checkout versi lama dan `docker compose up -d --build`.

Migrasi v2 tidak kompatibel dengan kode v1 (kode v1 tidak tahu `account_id`),
jadi langkah 2 wajib.

---

## 6. Catatan keamanan

- Token akun **dienkripsi Fernet** di SQLite; token plaintext tidak pernah
  ditulis ke log maupun ditampilkan di HTML.
- Semua token akun otomatis disensor dari log saat startup.
- `ACCOUNTS_ENCRYPTION_KEY` setara kunci semua token: perlakukan seperti
  password. Jangan simpan di repo, jangan kirim lewat chat.
- Backup database **tanpa** kunci enkripsi tidak bisa dipulihkan tokennya.
  Simpan keduanya di tempat berbeda.
