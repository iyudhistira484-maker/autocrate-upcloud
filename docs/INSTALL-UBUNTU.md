# Instalasi di Ubuntu (22.04 / 24.04 LTS)

> **Baru pertama kali memasang?** Mulai dari
> [`DEPLOY-VPS.md`](DEPLOY-VPS.md) — panduan langkah-demi-langkah dari VPS
> kosong, termasuk skrip penyiapan `.env` otomatis dan jebakan http vs https.
> Dokumen ini untuk pemasangan yang lebih rinci (systemd, nginx, metrik).

Dua jalur. **Docker** lebih singkat dan jadi pilihan default; **systemd**
dipakai bila server tidak boleh menjalankan Docker.

Sebelum mulai, siapkan:

- token API UpCloud (Hub → Account → API tokens) dengan izin baca/tulis server;
- token bot Telegram dari [@BotFather](https://t.me/BotFather);
- ID Telegram numerik Anda (mis. dari [@userinfobot](https://t.me/userinfobot));
- domain (opsional tapi disarankan) untuk TLS.

---

## A. Docker Compose (disarankan)

### 1. Pasang Docker

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"   # logout/login agar berlaku
```

### 2. Ambil kode dan siapkan konfigurasi

```bash
sudo mkdir -p /opt && cd /opt
sudo git clone https://github.com/iyudhistira484-maker/autocrate-upcloud.git
sudo chown -R "$USER":"$USER" autocrate-upcloud
cd autocrate-upcloud
cp .env.example .env
```

Isi `.env` minimal baris berikut (sisanya boleh dibiarkan):

```ini
UPCLOUD_API_TOKEN=ucat_...
TELEGRAM_BOT_TOKEN=123456:ABC...
ALLOWED_TELEGRAM_IDS=123456789
ADMIN_USERNAME=admin
ADMIN_PASSWORD_HASH='$argon2id$...'
SESSION_SECRET=...
PUBLIC_BASE_URL=https://panel.contoh.id
ALLOWED_HOSTS=panel.contoh.id
DRY_RUN=true
```

Buat dua nilai rahasia itu tanpa mengetik manual. **Urutannya penting**: image
belum ada sebelum `docker compose build`, jadi pakai salah satu cara berikut.

Cara cepat tanpa image (pakai venv sementara di host):

```bash
sudo apt-get install -y python3-venv
python3 -m venv /tmp/hashvenv
/tmp/hashvenv/bin/pip -q install -r requirements.txt
/tmp/hashvenv/bin/python -m app.core.cli hash-password   # -> ADMIN_PASSWORD_HASH
/tmp/hashvenv/bin/python -m app.core.cli gen-secret      # -> SESSION_SECRET
rm -rf /tmp/hashvenv
```

Atau setelah `docker compose build`, jalankan lewat image:

```bash
docker run --rm -it autocrate-upcloud:local python -m app.core.cli hash-password
docker run --rm    autocrate-upcloud:local python -m app.core.cli gen-secret
```

Alternatif tanpa image (pakai Python di host):

```bash
sudo apt-get install -y python3-venv
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m app.core.cli hash-password      # tempel hasilnya ke ADMIN_PASSWORD_HASH
python -m app.core.cli gen-secret         # tempel hasilnya ke SESSION_SECRET
deactivate
```

> **Tanda `$` di `.env`**: hash argon2 mengandung `$`. Bungkus nilainya dengan
> tanda kutip tunggal (`ADMIN_PASSWORD_HASH='$argon2id$...'`) supaya Compose
> tidak menganggapnya variabel.

### 3. Nyalakan

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f web
```

Dashboard: `http://127.0.0.1:8000` (hanya localhost). Verifikasi:

```bash
curl -fsS http://127.0.0.1:8000/healthz   # {"status":"ok","version":"1.0.0","dry_run":true}
curl -fsS http://127.0.0.1:8000/readyz    # 200 {"status":"ready","database":"ok",...}
curl -sI http://127.0.0.1:8000/login | grep -i content-security-policy
```

`/readyz` mengembalikan **503** bila database tidak bisa ditulis (volume belum
ter-mount, izin salah, atau disk penuh) — pakai ini sebagai pemeriksaan pertama
saat ada masalah.

### 4. Bot Telegram

Pilih **satu** mekanisme:

| Pilihan | Setelan | Cara jalan |
|---|---|---|
| Webhook (perlu domain https) | `TELEGRAM_USE_WEBHOOK=true`, `TELEGRAM_WEBHOOK_SECRET=<acak>`, `TELEGRAM_WEBHOOK_PATH=/tg/<acak>` | sudah otomatis di container `web` |
| Polling | `TELEGRAM_USE_WEBHOOK=false` | `docker compose --profile bot up -d` |

Jangan menyalakan keduanya: Telegram hanya mengizinkan satu jalur per token.

### 5. TLS dengan Caddy (opsional, disarankan)

```bash
sudo apt-get install -y caddy
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile          # ganti panel.contoh.id
sudo systemctl reload caddy
```

Lalu di `.env`: `PUBLIC_BASE_URL=https://...`, `ALLOWED_HOSTS=...`,
`TRUSTED_PROXY_HEADERS=true`, `docker compose up -d` (restart agar terbaca).

`TRUSTED_PROXY_HEADERS=true` hanya aman bila proxy **menimpa** `X-Forwarded-For`
(bukan menambahkan). Kedua contoh di `deploy/` sudah begitu — Caddy memakai
`header_up X-Forwarded-For {remote_host}`, Nginx memakai
`proxy_set_header X-Forwarded-For $remote_addr`. Bila memakai
`$proxy_add_x_forwarded_for`, klien bisa memutar nilai header untuk melewati
rate limit login.

### 6. Update

```bash
cd /opt/autocrate-upcloud
git pull
docker compose up -d --build
```

Data ada di volume `autocrate-data` (SQLite), tidak ikut terhapus.

---

## B. Tanpa Docker (systemd + venv)

### 1. Paket sistem

```bash
sudo apt-get update
sudo apt-get install -y python3.12 python3.12-venv python3-pip git curl tzdata
sudo timedatectl set-timezone Asia/Jakarta
```

### 2. Pengguna, kode, dan venv

```bash
sudo useradd --system --create-home --home-dir /opt/autocrate-upcloud --shell /usr/sbin/nologin autocrate
sudo mkdir -p /etc/autocrate /var/lib/autocrate
sudo chown autocrate:autocrate /var/lib/autocrate
sudo chmod 700 /var/lib/autocrate

sudo git clone https://github.com/iyudhistira484-maker/autocrate-upcloud.git /opt/autocrate-upcloud
sudo chown -R autocrate:autocrate /opt/autocrate-upcloud
sudo -u autocrate python3 -m venv /opt/autocrate-upcloud/.venv
sudo -u autocrate /opt/autocrate-upcloud/.venv/bin/pip install -r /opt/autocrate-upcloud/requirements.txt
```

### 3. Berkas environment

```bash
sudo install -m 600 -o root -g autocrate /opt/autocrate-upcloud/.env.example /etc/autocrate/autocrate.env
sudo nano /etc/autocrate/autocrate.env
```

Wajib beda dari contoh:

```ini
DATABASE_URL=sqlite+pysqlite:////var/lib/autocrate/autocrate.db
ADMIN_USERNAME=admin
SESSION_SECRET=<hasil gen-secret>
ALLOWED_HOSTS=panel.contoh.id,localhost,127.0.0.1
```

Buat hash password & secret sebagai pengguna biasa:

```bash
cd /opt/autocrate-upcloud
python3 -m venv /tmp/hashvenv && /tmp/hashvenv/bin/pip -q install -r requirements.txt
/tmp/hashvenv/bin/python -m app.core.cli hash-password
/tmp/hashvenv/bin/python -m app.core.cli gen-secret
rm -rf /tmp/hashvenv
```

Periksa konfigurasi (tidak menampilkan nilai rahasia):

```bash
sudo -u autocrate /opt/autocrate-upcloud/.venv/bin/python -m app.core.cli \
  check-config --env-file /etc/autocrate/autocrate.env
```

`--env-file` membaca berkas itu apa adanya (komentar diabaikan, tanda kutip
ditangani benar) **tanpa** menimpa variabel yang sudah ada di lingkungan. Jangan
memakai trik `env $(cat ... | xargs)`: nilai berisi spasi atau `#` akan pecah,
dan kegagalannya tidak terlihat — perintahnya tetap keluar dengan status 0
walaupun berkas tidak ikut terbaca.

Keluaran yang diharapkan: semua baris `terisi`/`cukup panjang`/`argon2id`, lalu
"Tidak ada masalah konfigurasi yang terdeteksi." (keluar kode 0).

### 4. Unit systemd

```bash
sudo cp /opt/autocrate-upcloud/deploy/autocrate-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now autocrate-web
sudo systemctl status autocrate-web --no-pager
journalctl -u autocrate-web -n 50 --no-pager
```

Bot polling (hanya bila `TELEGRAM_USE_WEBHOOK=false`):

```bash
sudo cp /opt/autocrate-upcloud/deploy/autocrate-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now autocrate-bot
```

### 5. Reverse proxy

Caddy atau Nginx: lihat `deploy/Caddyfile.example` / `deploy/nginx.conf.example`.
Aplikasi hanya mendengarkan `127.0.0.1:8000`; proxy yang menghadap internet.

### 6. Update

```bash
cd /opt/autocrate-upcloud
sudo -u autocrate git pull
sudo -u autocrate .venv/bin/pip install -r requirements.txt
sudo systemctl restart autocrate-web autocrate-bot
```

---

### 7. Firewall

Hanya SSH dan port TLS yang perlu terbuka. Dashboard **tidak** dibuka langsung:
Caddy/Nginx yang menghadap internet.

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp     # redirect ke https + tantangan ACME
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

Cek dari luar bahwa `:8000` tertutup:

```bash
curl -m 5 http://IP-VPS:8000/healthz    # harus gagal (connection refused/timeout)
```

Pastikan Anda punya akses konsol VPS sebelum mengaktifkan `ufw`; salah aturan
bisa mengunci diri sendiri.

## Setelah terpasang

1. **Tetap `DRY_RUN=true`** sampai semua alur dicoba. Di mode ini tidak ada
   server nyata yang dibuat/diubah/dihapus.
2. Masuk ke dashboard, cek **Pengaturan**: saldo, batas resource, dan apakah
   zone/plan/template terbaca. Bila token salah, halaman menampilkan
   "Akun tidak bisa dibaca" beserta perbaikannya.
3. Buat satu VPS percobaan di DRY_RUN, cek alur progres, lalu hapus.
4. Baru ubah `DRY_RUN=false`, restart service, dan coba satu VPS murah.
5. Atur `MAX_SERVERS`, `MIN_CREDITS_REQUIRED`, dan `MAX_MONTHLY_COST` sesuai
   anggaran.

### Kalau ada yang rusak

| Situasi | Dokumen |
|---|---|
| Aplikasi jalan tetapi perilakunya salah (login, token, VPS gagal) | [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) |
| Data/akses hilang, database rusak, perlu restore, lupa sandi | [`PEMULIHAN.md`](PEMULIHAN.md) |
| Upgrade dari instalasi satu akun | [`UPGRADE-MULTI-AKUN.md`](UPGRADE-MULTI-AKUN.md) |
| Merilis versi baru (bila Anda mem-fork) | [`RILIS.md`](RILIS.md) |

## Back-up

SQLite berada di satu berkas (plus `-wal`/`-shm`). Back-up aman saat aplikasi
berhenti, atau pakai perintah online:

```bash
# Docker
docker compose exec web python -c "import sqlite3;src=sqlite3.connect('/data/autocrate.db');dst=sqlite3.connect('/data/backup.db');src.backup(dst)"

# systemd
sudo -u autocrate sqlite3 /var/lib/autocrate/autocrate.db ".backup '/var/lib/autocrate/backup.db'"
```

**Dua hal yang wajib ikut dicadangkan:**

1. **`.env`** — berisi `ACCOUNTS_ENCRYPTION_KEY`. Cadangan database tanpa kunci
   ini **tidak bisa memulihkan token akun**. Simpan di tempat terpisah.
2. Cadangan yang **belum pernah diuji restore** bukan cadangan.

Cara mengembalikan, memasang backup harian otomatis, dan menjalankan uji
restore ada di **[`PEMULIHAN.md`](PEMULIHAN.md)** (§2 database rusak, §8 backup
harian). Jalankan uji restore itu **sehari setelah pemasangan**, selagi
tenang — bukan saat sudah panik.

## Metrik dan alerting (opsional)

`/healthz` hanya menjawab "proses hidup". Untuk tahu **apa yang terjadi**
sebelum pengguna mengeluh, aktifkan metrik Prometheus.

```bash
# 1. buat token
python -m app.core.cli gen-secret
# 2. isi .env
#    METRICS_TOKEN=<tempel hasil di atas>
# 3. restart
docker compose up -d web
# 4. uji
curl -s -H "Authorization: Bearer $METRICS_TOKEN" http://127.0.0.1:8000/metrics | head
```

Tanpa `METRICS_TOKEN`, rute `/metrics` **tidak ada** (404) — sengaja, karena
metrik operasional membocorkan pola pemakaian.

Metrik yang tersedia:

| Metrik | Kegunaan |
|---|---|
| `autocrate_build_info` | versi + mode (dry-run, multi-akun) yang sedang jalan |
| `autocrate_http_requests_total` | request per metode/path berpola/status |
| `autocrate_http_request_duration_seconds` | sebaran latensi request |
| `autocrate_actions_total` | aksi (buat/start/stop/hapus) per hasil |
| `autocrate_action_duration_seconds` | lama aksi yang memanggil UpCloud |
| `autocrate_servers_managed` | jumlah VPS tercatat per akun |

Label **tidak** memuat hostname server, nama akun, IP, maupun nominal uang.

Contoh aturan alerting:

```yaml
# prometheus/alert.yml
groups:
  - name: autocrate
    rules:
      - alert: AutocrateMati
        expr: up{job="autocrate"} == 0
        for: 5m
      - alert: AutocrateBanyakError
        expr: sum(rate(autocrate_http_requests_total{status=~"5.."}[5m])) > 0.2
        for: 10m
      - alert: AutocrateAksiGagal
        expr: increase(autocrate_actions_total{outcome="gagal"}[15m]) > 3
```

Tidak punya Prometheus? Cukup pantau `/readyz` dengan Uptime Kuma atau
cron + notifikasi Telegram — itu sudah menangkap kasus paling umum
(container mati, database tidak bisa ditulis).
