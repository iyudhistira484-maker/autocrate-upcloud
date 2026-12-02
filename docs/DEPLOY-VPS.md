# Deploy ke VPS dari nol

Panduan ini mengasumsikan: **VPS baru Ubuntu 24.04**, Anda punya akses SSH,
dan belum ada apa pun terpasang. Waktu ±15 menit, ditambah ±5 menit menunggu
image.

Tiga jalur, pilih satu:

| Jalur | Cocok untuk | Butuh domain? |
|---|---|---|
| **A. Coba cepat** (IP + port 8000) | uji coba dulu, jaringan lokal | tidak |
| **B. Produksi** (domain + Caddy/TLS) | dipakai sehari-hari | ya |
| **C. Tanpa Docker** | tidak mau Docker, pakai systemd | tidak |

> **Penting sebelum mulai:** baca "Kenapa https vs http penting" di bawah.
> Salah pilih di sini adalah penyebab #1 login gagal 403 "sesi kedaluwarsa".

---

## 0. Siapkan yang dibutuhkan (sekali, di semua jalur)

### a. Token UpCloud

1. Masuk <https://hub.upcloud.com> → **Account → API tokens → Create token**.
2. Simpan tokennya; ia hanya tampil sekali.

### b. Token bot Telegram

1. Chat `@BotFather` → `/newbot` → ikuti instruksi.
2. Simpan token `123456:ABC...`.
3. Cari **id Telegram Anda**: chat `@userinfobot`, ia membalas `Id: 123456789`.

### c. Masuk ke VPS

> **Satu aturan yang menghindari banyak kebingungan:** seluruh panduan ini
> dijalankan sebagai `root` **di dalam folder repo**. Bila Anda sudah `root`,
> jangan pakai `sudo -i` lagi — perintah itu memindahkan Anda ke `/root`,
> sehingga `git pull` berikutnya gagal dengan `fatal: not a git repository`
> dan tidak ada perintah yang berjalan. Kalau prompt menampilkan `~#`,
> kembali dulu dengan `cd /opt/autocrate`.

```bash
ssh root@IP_VPS
apt update && apt upgrade -y
```

### d. Pasang Docker

```bash
curl -fsSL https://get.docker.com | sh
docker --version && docker compose version
```

---

## Jalur A — coba cepat, akses lewat http://IP:8000

Cocok untuk melihat tampilannya dulu. **Jangan dipakai terbuka di internet**:
sandi dan sesi lewat http tanpa enkripsi.

```bash
apt install -y git
git clone https://github.com/iyudhistira484-maker/autocrate-upcloud.git /opt/autocrate
cd /opt/autocrate
git checkout v1.1.2          # versi rilis, bukan main
```

### 1. Buat `.env` otomatis

```bash
python3 -m venv /tmp/setup && /tmp/setup/bin/pip -q install argon2-cffi pydantic-settings python-dotenv
/tmp/setup/bin/python -m scripts.setup_env --domain http://IP_VPS:8000
```

Skrip akan:
- meminta **sandi admin** (tersembunyi, minimal 12 karakter),
- membuat `SESSION_SECRET` dan `ACCOUNTS_ENCRYPTION_KEY` acak,
- mengisi `ADMIN_PASSWORD_HASH` (dikutip tunggal karena mengandung `$`),
- menyetel `ALLOWED_HOSTS`, `PUBLIC_BASE_URL`,
- **mematikan cookie `Secure` dan HSTS** karena ini http,
- `chmod 600 .env`,
- menjalankan `check-config` di akhir.

### 2. Isi token yang tersisa

```bash
nano .env
```

Ganti tiga baris ini:

```ini
UPCLOUD_API_TOKEN=ucat_...        # token langkah 0a
TELEGRAM_BOT_TOKEN=123456:ABC...  # token langkah 0b
ALLOWED_TELEGRAM_IDS=123456789    # id Anda dari langkah 0b
```

Periksa lagi:

```bash
docker compose run --rm web python -m app.core.cli check-config
```

Harus berakhir `Tidak ada masalah konfigurasi yang terdeteksi.`
Kalau ada `belum diisi (masih contoh)`, berarti ada baris yang terlewat.

### 3. Buka akses

Secara bawaan aplikasi hanya mendengarkan di `127.0.0.1`, jadi belum bisa
dibuka dari komputer Anda. Ada dua cara — **coba dulu yang pertama**, karena
tidak menyentuh firewall sama sekali:

**Cara 3a — SSH tunnel (paling aman, tanpa buka port).**

Jalankan di **komputer Anda**, bukan di VPS:

```bash
ssh -N -L 8000:127.0.0.1:8000 root@IP_VPS
```

Biarkan terminal itu terbuka, lalu buka `http://localhost:8000`. Tidak perlu
mengubah `docker-compose.yml`, tidak perlu mengurus firewall. Untuk cara ini
`.env` dibuat dengan `--domain http://localhost:8000`.

Bila muncul `Permission denied (publickey)`: itu artinya langkah ini
**dijalankan di dalam VPS**, bukan di laptop. Keluar dulu (`exit`), lalu
jalankan dari terminal komputer Anda sendiri. Bila tetap ditolak dari laptop,
berarti kunci privat yang dipakai membuat instance tidak ada di mesin itu —
lewati tunnel dan pakai cara 3b.

> **Jangan jalankan `docker compose` sebagai pengguna biasa.** `.env` bermode
> `600` milik root, sehingga `ubuntu` akan mendapat
> `open .env: permission denied`. Selalu sebagai root, atau awali dengan `sudo`.

**Cara 3b — buka port 8000 ke jaringan.**

```bash
cd /opt/autocrate      # berkas contoh ada di folder repo, bukan di /root
ls docker-compose.override.example.yml    # bila "No such file": git pull dulu
cp docker-compose.override.example.yml docker-compose.override.yml
docker compose up -d
```

Berkas contoh ini baru ada sejak **v1.2.0**. Di versi lebih lama, berkasnya
belum ada dan pesannya `cp: cannot stat ... No such file or directory`.

**Jangan menyunting `docker-compose.yml` langsung.** Berkas itu dilacak git:
suntingan Anda akan hilang pada `git pull` berikutnya, dan `git pull` bahkan
menolaknya dengan `error: Your local changes would be overwritten`. Compose
membaca `docker-compose.override.yml` secara otomatis, dan berkas itu sudah
diabaikan git. Isinya memang hanya mengganti port — sisa setelan tetap dari
`docker-compose.yml`.

Bila ingin membatasi hanya ke IP tertentu, port di override bisa ditulis
`"IP_ANDA:8000:8000"`, tapi tetap batasi juga lewat firewall (lihat bawah).

Lalu buka port itu di **semua lapisan firewall** yang ada. Banyak image cloud
memasang aturan `iptables` bawaan yang bisa **menolak lebih dulu**, sehingga
`ufw allow` saja tidak berpengaruh. Periksa dulu, jangan berasumsi:

```bash
iptables -L INPUT -n --line-numbers | head -20
```

Image Ubuntu Oracle Cloud, misalnya, sudah membuka port 80/443 (bukan 8000)
dan memakai `policy DROP` — periksa nomor portnya di keluaran itu.

```bash
# 1) apakah aturannya sudah ada? (tidak akan menjalankan apa pun bila ada)
iptables -C INPUT -p tcp --dport 8000 -j ACCEPT 2>/dev/null \
  && echo "sudah ada, tidak perlu ditambah" \
  || iptables -I INPUT 1 -p tcp --dport 8000 -j ACCEPT

# 2) simpan agar tetap ada setelah reboot
iptables-save > /etc/iptables/rules.v4
apt install -y iptables-persistent
```

Sisipkan di **posisi 1** — cukup aman untuk satu port layanan, dan menghindari
menebak nomor baris `REJECT`. Perintah di atas idempoten: dijalankan dua kali
tidak membuat aturan ganda.

> **Jangan mengetik `N` apa adanya.** `iptables -I INPUT N …` dengan huruf `N`
> akan gagal dengan `Invalid rule number 'N'`. Itu placeholder, bukan perintah.

Kalau memakai `ufw` (Debian/Ubuntu polos), cukup:

```bash
ufw allow from IP_RUMAH_ANDA to any port 8000 proto tcp
ufw allow 22/tcp
ufw enable
```

Terakhir, buka juga di **firewall tingkat cloud** (bukan di dalam VPS):
Oracle Cloud → *Primary VNIC* → *Security Lists* → *Add Ingress Rule*
(source IP Anda, TCP, port 8000). AWS → *Security Group*. GCP → *VPC firewall*.

Batasi `source` ke IP Anda, jangan `0.0.0.0/0`, selama masih memakai http.

### 4. Nyalakan

```bash
docker compose up -d --build      # ±2–4 menit pada build pertama
docker compose ps                 # web harus "running (healthy)"
```

### 5. Buka

`http://IP_VPS:8000` → login `admin` + sandi yang Anda buat tadi.

**Pertama kali masuk, aplikasi mengarahkan Anda ke halaman Akun** — tambahkan
akun UpCloud di sana (tempel token dari langkah 0a). Setelah itu daftar VPS
bisa dibuka.

---

## Jalur B — produksi: domain + https (disarankan)

Sama seperti jalur A sampai langkah 2, dengan tiga perbedaan:

### 1. Arahkan domain ke VPS

Di DNS registrar: `A record` → `panel.contoh.com` → `IP_VPS`. Tunggu propagasi.

### 2. Buat `.env` untuk https

```bash
/tmp/setup/bin/python -m scripts.setup_env --domain panel.contoh.com
```

Tanpa `http://`, skrip menyimpulkan https: cookie `Secure` tetap aktif, HSTS
aktif.

### 3. Pasang reverse proxy + TLS otomatis (Caddy)

```bash
apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
  | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
  | tee /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install -y caddy
```

Repo sudah menyertakan contoh siap pakai (sudah mengatur HSTS, batas ukuran
body, dan `X-Forwarded-For` yang benar — jangan ditulis ulang sendiri):

```bash
cp deploy/Caddyfile.example /etc/caddy/Caddyfile
sed -i 's/panel.contoh.id/panel.contoh.com/' /etc/caddy/Caddyfile
systemctl reload caddy
```

Tambahkan juga di `.env` karena sekarang di belakang proxy:

```ini
TRUSTED_PROXY_HEADERS=true     # agar rate limit login memakai IP asli, bukan IP Caddy
```

Caddy mengurus sertifikat Let's Encrypt sendiri. **Jangan** ubah port di
`docker-compose.yml` — biarkan `127.0.0.1:8000` supaya hanya Caddy yang
menjangkau aplikasi.

### 4. Bot: pilih satu cara

| Cara | Setelan `.env` | Perintah |
|---|---|---|
| **Webhook** (disarankan bila punya domain) | `TELEGRAM_USE_WEBHOOK=true` | `docker compose up -d` |
| Polling | `TELEGRAM_USE_WEBHOOK=false` | `docker compose --profile bot up -d` |

Jangan jalankan keduanya: Telegram hanya mengizinkan satu mekanisme per token.

Bila bot tampak diam, **baca lognya** — nama service-nya `bot`, bukan nama
container:

```bash
docker compose logs --tail=30 bot      # benar
docker compose logs autocrate-bot      # SALAH: "no such service"
```

Diam tanpa galat hampir selalu berarti id Telegram Anda belum masuk
`ALLOWED_TELEGRAM_IDS` (nilai bawaan `123456789` adalah contoh).

---

## Jalur C — tanpa Docker (systemd)

```bash
apt install -y python3.12 python3.12-venv git sqlite3
id -u autocrate &>/dev/null || useradd -r -s /usr/sbin/nologin -d /var/lib/autocrate autocrate
mkdir -p /opt/autocrate /var/lib/autocrate
git clone https://github.com/iyudhistira484-maker/autocrate-upcloud.git /opt/autocrate
cd /opt/autocrate && git checkout v1.1.2

python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Unit systemd di repo mengasumsikan **path tertentu** — ikuti apa adanya agar
tidak perlu mengedit:

| Hal | Path yang diharapkan |
|---|---|
| kode + venv | `/opt/autocrate-upcloud` |
| berkas env | `/etc/autocrate/autocrate.env` |
| database | `/var/lib/autocrate/autocrate.db` |

```bash
mv /opt/autocrate /opt/autocrate-upcloud        # bila tadi memakai nama lain

mkdir -p /etc/autocrate
mv /opt/autocrate-upcloud/.env /etc/autocrate/autocrate.env
chmod 600 /etc/autocrate/autocrate.env
sed -i 's|^DATABASE_URL=.*|DATABASE_URL=sqlite+pysqlite:////var/lib/autocrate/autocrate.db|' \
  /etc/autocrate/autocrate.env

cp /opt/autocrate-upcloud/deploy/autocrate-web.service /etc/systemd/system/
chown -R autocrate:autocrate /var/lib/autocrate /opt/autocrate-upcloud

sudo -u autocrate /opt/autocrate-upcloud/.venv/bin/python -m app.core.cli db-init
systemctl daemon-reload
systemctl enable --now autocrate-web
systemctl status autocrate-web --no-pager
```

Bot (bila memakai polling): `deploy/autocrate-bot.service` dengan cara sama.

---

## Setelah jalan — periksa lima hal ini

```bash
# 1. proses sehat
docker compose ps                                  # atau: systemctl status autocrate-web
curl -fsS localhost:8000/healthz                   # {"status":"ok","version":"1.1.2",...}
curl -fsS localhost:8000/readyz                    # {"status":"ready","database":"ok"}

# 2. login berhasil
#    (buka browser, jangan hanya percaya curl)

# 3. akun UpCloud terbaca
docker compose exec web python -m app.core.cli account-list

# 4. mode aman dulu
docker compose exec web python -m app.core.cli check-config   # DRY_RUN true

# 5. bot menjawab
#    kirim /start ke bot Anda
```

### Ganti dari DRY_RUN ke sungguhan

Setelah yakin tampilannya benar:

```bash
sed -i 's/^DRY_RUN=.*/DRY_RUN=false/' .env
docker compose up -d
```

**`docker compose up -d` saja tidak menerapkan perubahan `DRY_RUN`.** Variabel
itu dibaca saat aplikasi mulai, dan container lama tidak dibuat ulang karena
image-nya tidak berubah. Selalu pastikan container benar-benar berganti:

```bash
docker compose up -d
docker compose ps                          # umur container harus beberapa detik
curl -sS http://127.0.0.1:8000/healthz     # harus "dry_run": false
```

Bila `dry_run` masih `true`, pakai `docker compose up -d --force-recreate`.

**Bot punya `DRY_RUN` sendiri.** Bot adalah service terpisah dan menyimpan
nilai itu saat ia mulai; membuat ulang web tidak mengubah bot. Kalau Anda
memakai polling, wajib:

```bash
docker compose --profile bot up -d --force-recreate
docker compose logs --tail=5 bot | grep DRY_RUN    # harus DRY_RUN=False
```

Kalau lupa, web sudah sungguhan sementara bot masih pura-pura — dan itu sulit
disadari karena keduanya tampak normal.

Mulai dari membuat **satu** VPS kecil, lalu hapus. Baru setelah itu dipakai
sehari-hari.

---

## Kenapa https vs http penting (penyebab #1 login gagal)

Bila `PUBLIC_BASE_URL` memakai `https://` tetapi Anda membuka `http://IP:8000`:

1. aplikasi mengirim cookie sesi dengan atribut **`Secure`**,
2. browser **membuang** cookie itu karena koneksinya bukan https,
3. formulir login tiba tanpa sesi → ditolak **403 "Sesi kedaluwarsa atau token
   keamanan tidak cocok"** padahal sandi benar.

Perbaikannya salah satu:

```ini
# akses lewat http (IP:8000)
PUBLIC_BASE_URL=http://IP_VPS:8000
SESSION_COOKIE_SECURE=false
ALLOW_INSECURE_HTTP=true
```

atau pasang TLS (jalur B) dan biarkan `https://`.

Gejala lain yang mirip: pesan ini juga muncul kalau Anda membuka dashboard
lewat dua tab berbeda dengan sesi berbeda, atau setelah `.env`
`SESSION_SECRET` diganti (semua sesi lama otomatis tidak sah).

---

## Update ke versi baru

```bash
cd /opt/autocrate
docker compose exec web python -m app.core.cli db-init   # cadangan otomatis
git fetch --tags && git checkout v1.1.2                  # versi tujuan
docker compose up -d --build
docker compose exec web python -m app.core.cli version
```

Bila memakai image rilis (bukan build lokal), ganti `build:` dengan
`image: ghcr.io/iyudhistira484-maker/autocrate-upcloud:1.1.2`.

Skema database dinaikkan otomatis saat start, dengan cadangan
`pre-v<N>-<waktu>.db` di folder database.

---

## Kalau ada yang salah

| Gejala | Ke mana |
|---|---|
| Login ditolak, token error, VPS gagal dibuat | [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) |
| Lupa sandi, database rusak, container restart terus | [`PEMULIHAN.md`](PEMULIHAN.md) |
| Mau tahu bentuk data API UpCloud sungguhan | [`LIVE-TEST.md`](LIVE-TEST.md) |
| Ingin alerting (Prometheus/Uptime Kuma) | `INSTALL-UBUNTU.md` bagian "Metrik dan alerting" |
| Pemasangan lanjutan (systemd manual, nginx) | `INSTALL-UBUNTU.md`, `deploy/` |
