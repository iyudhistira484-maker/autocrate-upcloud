# Troubleshooting

Diurutkan dari yang paling sering terjadi. Perintah `docker compose` di bawah
dijalankan dari folder repo; untuk pemasangan systemd lihat kolom "systemd".

> **Beda dengan [`PEMULIHAN.md`](PEMULIHAN.md).**
> Dokumen ini untuk **aplikasi jalan tapi perilakunya salah** (login ditolak,
> token error, VPS gagal dibuat).
> Pindah ke **[runbook pemulihan](PEMULIHAN.md)** bila **data atau akses
> hilang**: lupa sandi admin, database rusak/terhapus, semua token gagal
> didekripsi, container restart terus, atau butuh memasang backup harian.

### Daftar cepat → runbook pemulihan

| Situasi | Bagian di `PEMULIHAN.md` |
|---|---|
| Lupa sandi admin / terkunci | §1 Lupa sandi admin |
| Database rusak, terhapus, atau perlu restore cadangan | §2 Database rusak atau terhapus |
| Semua akun error "token tidak bisa didekripsi" | §4 Semua token akun gagal didekripsi |
| Container `restarting` terus | §3 Aplikasi mati / container restart terus |
| VPS tidak muncul lagi setelah akun dihapus | §5 Akun UpCloud tertinggal / VPS jadi yatim |
| Mau backup otomatis harian | §8 Backup harian |

---

## 1. Dashboard tidak bisa dibuka

```bash
docker compose ps                       # web harus "running (healthy)"
docker compose logs --tail=80 web
ss -ltnp | grep 8000
curl -v http://127.0.0.1:8000/healthz
curl -v http://127.0.0.1:8000/readyz    # 503 = DB tidak bisa ditulis (volume/izin)
```

| Gejala di log | Sebab | Perbaikan |
|---|---|---|
| `unable to open database file` | folder data tidak ada / tidak bisa ditulis | pastikan volume `/data` ter-mount; `docker compose down && docker compose up -d`; untuk systemd cek `ReadWritePaths=/var/lib/autocrate` dan owner `autocrate` |
| `Address already in use` | port 8000 dipakai proses lain | ubah `127.0.0.1:8000:8000` di `docker-compose.yml` |
| `Invalid host header` / HTTP 400 | `ALLOWED_HOSTS` tidak memuat domain/IP yang dipakai | tambahkan host tersebut (`ALLOWED_HOSTS=panel.contoh.id,localhost,127.0.0.1`) lalu restart |
| `TELEGRAM_WEBHOOK_SECRET wajib diisi` | `TELEGRAM_USE_WEBHOOK=true` tanpa secret | isi secret acak, atau set `TELEGRAM_USE_WEBHOOK=false` |

Kalau `docker compose ps` menunjukkan `unhealthy` tapi log normal, cek
`curl` di dalam container: `docker compose exec web curl -fsS localhost:8000/healthz`.

---

## 2. Tidak bisa login

| Gejala | Sebab | Perbaikan |
|---|---|---|
| "Username atau password salah" padahal benar | hash tidak cocok / `$` di `.env` rusak | bungkus hash dengan kutip tunggal; buat ulang dengan `python -m app.core.cli hash-password` |
| Terkunci setelah salah 5× | rate limit login | tunggu 5 menit atau restart container (lihat `PEMULIHAN.md` §1) |
| **Lupa sandi sama sekali** | — | [`PEMULIHAN.md` §1](PEMULIHAN.md#1-lupa-sandi-admin-dashboard) |
| Langsung "Terlalu banyak percobaan" | rate limit `LOGIN_RATE_LIMIT_ATTEMPTS` | tunggu `LOGIN_RATE_LIMIT_WINDOW_SECONDS` atau restart container (hitungan ada di memori) |
| Login sukses tapi kembali ke halaman login | cookie tidak tersimpan | pakai https + `PUBLIC_BASE_URL` yang sesuai; `SESSION_COOKIE_SECURE=auto` akan menolak cookie lewat http bila URL publik https |
| `SESSION_SECRET minimal 32 karakter` | secret pendek atau kosong | `python -m app.core.cli gen-secret` |
| "Sesi kedaluwarsa atau token keamanan tidak cocok" saat menyimpan form | cookie sesi hilang (tab lama, restart, beda host) | muat ulang halaman lalu ulangi; pastikan hanya satu host yang dipakai (jangan campur IP dan domain) |

Cek cepat konfigurasi tanpa membocorkan rahasia:

```bash
docker compose exec web python -m app.core.cli check-config
```

---

## 3. Token UpCloud ditolak / data referensi kosong

> Bila pesannya *"Token akun tidak bisa didekripsi: ACCOUNTS_ENCRYPTION_KEY
> berbeda …"*, itu bukan token yang salah melainkan **kunci enkripsi** yang
> berubah — ikuti [`PEMULIHAN.md` §4](PEMULIHAN.md#4-semua-token-akun-gagal-didekripsi).

Halaman Pengaturan menampilkan "Akun tidak bisa dibaca" atau form buat kosong.

| Gejala | Sebab | Perbaikan |
|---|---|---|
| `Token API UpCloud tidak valid atau kedaluwarsa` | token salah, sudah dihapus, atau kurang izin | buat token baru di Hub → API tokens, ganti `UPCLOUD_API_TOKEN`, restart |
| `UPCLOUD_API_TOKEN tampak terlalu pendek` (saat start) | terpotong saat menempel | salin ulang tanpa spasi/baris baru |
| `Tidak ada zone publik yang tersedia` | respons API kosong / akun sedang dibatasi | cek di Hub apakah akun aktif; tekan "Muat ulang cache" di Pengaturan |
| Saldo tampil tapi plan kosong | API hanya mengembalikan plan yang `current_offering` | normal bila akun trial; hubungi support UpCloud bila tidak sesuai |

Setelah mengubah token: `docker compose up -d` (recreate) atau
`sudo systemctl restart autocrate-web`. Cache referensi 1 jam — pakai tombol
**Muat ulang cache** agar tidak menunggu.

---

## 4. Pembuatan VPS gagal

Pesan di halaman progres menyebut sebabnya; ini yang paling sering:

| Pesan | Arti | Tindakan |
|---|---|---|
| `Batas N VPS tercapai (M aktif)` | `MAX_SERVERS` | naikkan bila perlu, atau hapus VPS yang tidak dipakai |
| `Saldo kredit X di bawah minimum Y` | kredit di bawah `MIN_CREDITS_REQUIRED` | isi kredit di hub.upcloud.com atau turunkan batas |
| `Estimasi biaya bulanan X melewati batas MAX_MONTHLY_COST Y` | plan/storage terlalu mahal | pilih plan kecil atau naikkan batas |
| `Zone tidak tersedia` | zone tidak ada di daftar API saat itu | muat ulang cache, pilih zone lain |
| `Hostname ... sudah dipakai VPS ...` | sudah ada VPS dengan nama sama | ganti hostname |
| `Mode DRY_RUN aktif: ...` | aksi pada server nyata saat `DRY_RUN=true` | ubah `DRY_RUN=false` lalu restart |
| `Status started tidak tercapai dalam N detik (status terakhir: ...)` | UpCloud lambat / template bermasalah | server mungkin sudah dibuat: **buka `/` dan cek** sebelum mencoba lagi |

**Penting:** jangan klik "Buat VPS" berulang saat progres macet. Kunci
idempotensi mencegah duplikat dalam satu form, tapi tab baru = form baru.
Kalau ragu, cek daftar server dulu — biaya berjalan sejak server dibuat.

---

## 5. DRY_RUN membingungkan

- `DRY_RUN=true` (default): **tidak ada** panggilan tulis ke UpCloud.
  Pembuatan berjalan di `DryRunState` dengan UUID `dry-…`, jadi alur bisa
  dicoba penuh tanpa biaya.
- Start/stop/restart/hapus pada server **nyata** ditolak dengan pesan
  "Mode DRY_RUN aktif". Itu disengaja: data nyata tidak boleh berubah dalam
  mode uji.
- Untuk menyelesaikan: set `DRY_RUN=false` di `.env` dan restart. Mulai dari
  VPS murah.

---

## 6. Bot Telegram tidak merespons

> Bila container `bot` sendiri yang `restarting` atau mati, lihat
> [`PEMULIHAN.md` §6](PEMULIHAN.md#6-bot-telegram-tidak-merespons).

```bash
# cek token & allowlist tanpa membocorkan nilai
docker compose exec web python -m app.core.cli check-config
```

| Gejala | Sebab | Perbaikan |
|---|---|---|
| Bot diam total | `ALLOWED_TELEGRAM_IDS` kosong/salah → semua ditolak | isi ID numerik, pisahkan dengan koma |
| "Akses ditolak" | ID Anda tidak ada di allowlist | tambahkan, restart bot |
| Bot hidup lalu mati | dua proses bot bersamaan (webhook + polling) | jalankan salah satu saja |
| Update dibalas 404 di log web | `TELEGRAM_WEBHOOK_PATH` tidak cocok dengan URL terdaftar | daftarkan ulang: restart container setelah mengubah path |
| Hanya berjalan saat polling manual | `TELEGRAM_USE_WEBHOOK=false` tapi service bot tidak dinyalakan | `docker compose --profile bot up -d` |
| `TelegramNetworkError` saat start | server tidak bisa keluar ke internet / DNS | cek `curl -I https://api.telegram.org`, lalu restart |

Bot tidak pernah menulis token ke log; kalau terlihat `[REDACTED]`, itu filter
penyensor bekerja.

---

## 7. Tampilan tidak sesuai harapan

| Gejala | Sebab | Perbaikan |
|---|---|---|
| Font terlihat beda | berkas `app/web/static/fonts/*.woff2` tidak tersalin | pastikan image memuat folder `app/web/static`; cek Network tab untuk `/static/css/tokens.css` |
| Halaman tanpa warna/tata letak | CSP memblokir atau CSS 404 | `docker compose exec web ls app/web/static/css`; jangan menaruh dashboard di belakang proxy yang menulis ulang path `/static` |
| Mode gelap tidak bertahan | `localStorage` diblokir mode privat | pilih ulang tema; tidak ada data lain yang disimpan |
| Angka biaya `—` | zone tidak punya harga storage di `/price` | bukan bug: harga tidak dikarang. Pilih zone lain atau cek harga di Hub |
| Tombol salin tidak bekerja | halaman diakses lewat http bukan localhost | Clipboard API butuh secure context; pakai https atau localhost |

---

## 8. Log dan audit

Log aplikasi: `docker compose logs web` / `journalctl -u autocrate-web`.
Log aktivitas pengguna: halaman **Log** di dashboard (hanya-tambah, tidak bisa
dihapus dari UI). Mencari satu kejadian:

```bash
docker compose exec web python - <<'PY'
import sqlite3, json
db = sqlite3.connect("/data/autocrate.db")
db.row_factory = sqlite3.Row
for row in db.execute(
    "select created_at, actor_kind, actor_id, action, status, target_label, message "
    "from activity_logs order by id desc limit 20"
):
    print(json.dumps({k: row[k] for k in row.keys()}, ensure_ascii=False))
PY
```

Password sementara VPS tidak pernah ada di database; kalau terlewat, buat ulang
VPS atau gunakan konsol UpCloud.

---

## 9. Performa dan skala

- Jalankan **satu worker uvicorn**. Progres pembuatan disimpan di memori
  proses; dua worker = halaman progres bisa menunjuk job yang tidak ada.
- SQLite cukup untuk pemakaian pribadi/tim kecil. Bila butuh banyak penulis
  paralel, migrasikan ke Postgres (butuh driver + penyesuaian URL).
- Cache referensi UpCloud 1 jam (`UPCLOUD_CACHE_TTL_SECONDS`). Jangan
  menurunkannya ke bawah 60 detik: API punya rate limit.

---

## 10. Kumpulkan informasi saat melapor bug

```bash
docker compose version
docker compose ps
docker compose logs --tail=200 web
docker compose exec web python -m app.core.cli check-config
docker compose exec web python -c "import sys,fastapi,aiogram,httpx;print(sys.version);print(fastapi.__version__, aiogram.__version__, httpx.__version__)"
```

Sertakan juga langkah yang dilakukan dan pesan yang muncul di UI. **Jangan**
sertakan isi `.env` atau token; `check-config` sudah cukup untuk diagnosis.
