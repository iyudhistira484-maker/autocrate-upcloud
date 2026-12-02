# Runbook pemulihan (kalau ada yang rusak)

Kumpulan situasi "aplikasi tidak bisa dipakai" beserta langkah pemulihannya.
Semua perintah diuji pada instalasi Docker; versi systemd ditulis di sampingnya.

> **Belum yakin ini masalah data atau masalah perilaku?**
> Kalau aplikasi **jalan** tetapi hasilnya salah (login ditolak, token error,
> VPS gagal dibuat), buka [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) lebih
> dulu. Dokumen ini untuk **data atau akses yang hilang**.

> **Aturan pertama: jangan panik dan jangan menimpa data.**
> Sebelum mengubah apa pun, salin dulu berkas yang ada:
> `cp /data/autocrate.db /data/autocrate.db.sebelum-perbaikan`

---

## 1. Lupa sandi admin dashboard

Sandi **tidak disimpan** — yang disimpan hanya hash argon2id di
`ADMIN_PASSWORD_HASH`. Jadi "memulihkan sandi" = membuat hash baru.

```bash
# 1. buat hash baru (diminta dua kali, tidak muncul di layar)
docker compose exec web python -m app.core.cli hash-password
#    systemd:
sudo -u autocrate /opt/autocrate/.venv/bin/python -m app.core.cli hash-password

# 2. tempel hasilnya ke .env, ganti baris ADMIN_PASSWORD_HASH
#    PENTING: bungkus dengan tanda kutip tunggal karena hash mengandung '$'
#    ADMIN_PASSWORD_HASH='$argon2id$v=19$m=65536,t=3,p=4$....'

# 3. restart
docker compose up -d web
#    systemd: sudo systemctl restart autocrate-web
```

Kalau masih ditolak: pastikan tidak ada dua baris `ADMIN_PASSWORD_HASH` di
`.env` (yang terakhir menang, dan itu mungkin nilai lama).

**Terkunci karena salah sandi 5×?** Tunggu 5 menit (`LOGIN_RATE_LIMIT_WINDOW_SECONDS`),
atau restart container — penghitungnya di memori proses.

---

## 2. Database rusak atau terhapus

### 2a. Pulihkan dari cadangan

```bash
# 1. hentikan aplikasi supaya tidak ada penulisan saat berkas diganti
docker compose stop web bot

# 2. simpan yang rusak (jangan dihapus, mungkin masih bisa diselamatkan)
docker compose run --rm web sh -c 'mv /data/autocrate.db /data/rusak-$(date +%F-%H%M).db'

# 3. salin cadangan ke tempatnya
docker compose run --rm web sh -c 'cp /data/backup.db /data/autocrate.db'

# 4. hapus sisa WAL (WAJIB: WAL lama di atas database baru membuat data kacau)
docker compose run --rm web sh -c 'rm -f /data/autocrate.db-wal /data/autocrate.db-shm'

# 5. naikkan skema bila cadangan dari versi lama
docker compose run --rm web python -m app.core.cli db-init

# 6. nyalakan lagi
docker compose up -d
```

systemd: ganti langkahnya dengan `sudo systemctl stop autocrate-web autocrate-bot`,
`sudo -u autocrate cp ...`, dst, berkas di `/var/lib/autocrate/`.

**Verifikasi setelah restore:**

```bash
curl -fsS localhost:8000/readyz          # {"status":"ready","database":"ok"}
docker compose exec web python -m app.core.cli account-list   # akun & token terbaca
```

`account-list` penting: kalau token tampil sebagai `…abcd`, berarti
`ACCOUNTS_ENCRYPTION_KEY` sama dengan saat cadangan dibuat. Kalau muncul galat
dekripsi, **jangan** lanjut — lihat bagian 4.

### 2b. Cadangan juga rusak

Cari cadangan otomatis: setiap kali skema dinaikkan, aplikasi menyimpan
`pre-v1-<stempel>.db` (atau `pre-v0-…`) di folder yang sama dengan database,
sebelum migrasi dijalankan.

```bash
docker compose run --rm web sh -c 'ls -la /data/*.db /data/pre-*.db'
```

Pilih yang stempelnya paling baru sebelum kerusakan, lalu ulangi langkah 2a.

### 2c. Tidak ada cadangan sama sekali

Data yang masih mungkin diselamatkan: tabel `upcloud_accounts` (token
terenkripsi), `presets`, `activity_logs`. Bila berkas masih bisa dibuka
sebagai SQLite:

```bash
docker compose run --rm web python -c "
import sqlite3
src = sqlite3.connect('/data/rusak.db')
print(src.execute('pragma integrity_check').fetchone())
print(src.execute('select slug,label,is_default from upcloud_accounts').fetchall())
"
```

Kalau ini berhasil, buat database baru lalu isi ulang akun lewat
`account-add` (token perlu dibuat ulang di hub UpCloud). Preset dan log
biasanya bisa diabaikan; VPS **tidak** hilang karena hidup di UpCloud, bukan
di database ini.

---

## 3. Aplikasi mati / container restart terus

```bash
docker compose ps
docker compose logs --tail=80 web
docker compose logs --tail=80 bot
```

| Gejala di log | Penyebab | Perbaikan |
|---|---|---|
| `MULTI_ACCOUNT_ENABLED=true membutuhkan ACCOUNTS_ENCRYPTION_KEY` | multi-akun aktif tanpa kunci | isi kunci (`gen-secret`) atau set `MULTI_ACCOUNT_ENABLED=false` |
| `ACCOUNTS_ENCRYPTION_KEY minimal 32 karakter` | kunci terlalu pendek | buat baru dengan `gen-secret` |
| `ACCOUNTS_ENCRYPTION_KEY harus BERBEDA dari SESSION_SECRET` | kunci disalin | buat kunci baru dengan `gen-secret` |
| `Token akun tidak bisa didekripsi: ACCOUNTS_ENCRYPTION_KEY berbeda …` | kunci berbeda dari saat token disimpan | lihat bagian 4 |
| `database is locked` | dua proses menulis bersamaan | pastikan hanya satu container `web` |
| `permission denied: /data/autocrate.db` | volume dimiliki root | `docker compose run --rm --user root web chown -R app:app /data` |

---

## 4. Semua token akun gagal didekripsi

Gejala: `account-list` atau halaman Akun menampilkan galat dekripsi; log berisi
`Token akun tidak bisa didekripsi: ACCOUNTS_ENCRYPTION_KEY berbeda …`.

Penyebab hampir selalu satu: `ACCOUNTS_ENCRYPTION_KEY` berubah (atau `.env`
terbaca dari tempat lain).

```bash
# pastikan .env yang dipakai memang yang dimaksud
docker compose exec web python -c "
import os
k = os.environ.get('ACCOUNTS_ENCRYPTION_KEY','')
print('panjang:', len(k), '| sidik jari:', __import__('hashlib').sha256(k.encode()).hexdigest()[:12])
"
```

Bandingkan sidik jari itu dengan saat akun dibuat. Kalau berbeda:

1. **Jangan menimpa** `token_encrypted` yang ada.
2. Kembalikan `ACCOUNTS_ENCRYPTION_KEY` ke nilai lama, **atau**
3. Bila nilai lama benar-benar hilang: hapus akun (`account-remove <slug> --force`)
   lalu daftarkan ulang tokennya (`account-add`). Tokennya harus dibuat ulang di
   hub UpCloud; VPS tetap jalan di sana, hanya perlu didaftarkan ulang
   (`account-add` tidak menghapus VPS).

> Kunci enkripsi **wajib** disimpan di tempat terpisah dari database. Cadangan
> database tanpa kuncinya = token tidak bisa dipulihkan.

---

## 5. Akun UpCloud tertinggal / VPS jadi yatim

Terjadi bila akun dihapus saat masih punya VPS. Mulai versi 1.1.0 aplikasi
**menolak** menghapus akun seperti itu; ini hanya relevan untuk data lama.

1. Login ke <https://hub.upcloud.com> dengan akun tersebut.
2. Hapus atau pindahkan VPS yang tersisa.
3. Bila tokennya sudah hilang dari database, VPS tetap bisa dihapus dari hub.
4. Untuk membersihkan sisa catatan: `account-remove <slug> --force`.

---

## 6. Bot Telegram tidak merespons

| Cek | Perintah |
|---|---|
| proses hidup? | `docker compose ps bot` |
| token benar? | `docker compose logs bot \| grep -i "unauthorized"` |
| webhook menempel di tempat lain? | `curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"` |
| hanya user tertentu? | pastikan id Telegram Anda ada di `ALLOWED_TELEGRAM_IDS` |

Bila memakai webhook (`TELEGRAM_USE_WEBHOOK=true`), `PUBLIC_BASE_URL` harus
`https://` dan dapat dijangkau Telegram. Bila ragu, kembali ke mode polling:
set `TELEGRAM_USE_WEBHOOK=false`, restart, lalu hapus webhook lama:

```bash
curl "https://api.telegram.org/bot<TOKEN>/deleteWebhook"
```

---

## 7. Lupa `METRICS_TOKEN`

Tidak berbahaya — cukup buat yang baru:

```bash
docker compose exec web python -m app.core.cli gen-secret   # tempel ke .env
docker compose up -d web
```

---

## 8. Backup harian (pasang sekali, lupakan)

`/etc/cron.daily/autocrate-backup`:

```bash
#!/bin/sh
set -eu
DIR=/var/backups/autocrate
mkdir -p "$DIR"
STAMP=$(date +%F-%H%M)
docker compose -f /opt/autocrate/docker-compose.yml exec -T web \
  python -c "import sqlite3;s=sqlite3.connect('/data/autocrate.db');d=sqlite3.connect('/data/cadangan-$STAMP.db');s.backup(d)"
docker compose -f /opt/autocrate/docker-compose.yml exec -T web \
  sh -c "cp /data/cadangan-$STAMP.db /data/backup.db && rm -f /data/cadangan-$STAMP.db"
# simpan 14 hari terakhir di host
cp /var/lib/docker/volumes/autocrate_data/_data/backup.db "$DIR/autocrate-$STAMP.db"
find "$DIR" -name 'autocrate-*.db' -mtime +14 -delete
```

Lalu `chmod +x`. **Uji sekali dengan menjalankan langkah 2a memakai berkas
hasilnya** — cadangan yang belum pernah diuji restore bukan cadangan.

Hal yang harus ikut dicadangkan di luar database: **`.env`** (berisi
`ACCOUNTS_ENCRYPTION_KEY`, tanpa itu token tidak bisa didekripsi). Simpan di
tempat terpisah dari database.
