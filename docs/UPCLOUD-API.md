# Kontrak UpCloud API — hasil verifikasi

Dokumen ini mencatat **hanya** endpoint, field, dan perilaku yang dipakai
aplikasi, beserta sumbernya. Tujuannya agar tahap berikutnya tidak mengarang
apa pun. Yang tidak dapat dipastikan dari dokumentasi resmi ditandai
`VERIFIKASI` dan wajib dicek saat implementasi/pengujian.

Sumber yang dipakai saat menulis dokumen ini:

- Dokumentasi API resmi: <https://developers.upcloud.com/api/1.3>
  (server, storage, plan, zone, price, account, getting-started).
- Spesifikasi OpenAPI resmi yang diunduh dari
  `https://developers.upcloud.com/api/1.3/upcloud-openapi.json`
  (diumumkan Beta, "subject to change"); salinan kerja dipakai HANYA untuk
  membaca skema, bukan disertakan ke repo.
- SDK resmi: `UpCloudLtd/upcloud-go-api` (`upcloud/price.go`) dan
  `UpCloudLtd/upcloud-python-api` (contoh respons `/price`, `/plan`,
  `/storage/template`).

Base URL: `https://api.upcloud.com/1.3`
Auth: `Authorization: Bearer <token>` (format token saat ini `ucat_...`).
Semua request mengirim `Accept: application/json`; request bertubuh mengirim
`Content-Type: application/json`.

---

## 1. Akun & saldo

`GET /account`

```json
{ "account": { "username": "user", "credits": 125,
  "credits_breakdown": { "total_credits": 125,
    "account_credits": { "paid_credits": 25, "debt_credits": 0, "max_debt": 0 } },
  "resource_limits": { "cores": 64, "memory": 524288, "storage_total": 40960 } } }
```

- `credits` = saldo kredit saat ini (number). Dipakai untuk cek saldo.
- `credits_breakdown.total_credits` bila ada; fallback ke `credits`.
- `resource_limits.cores` / `.memory` / `.storage_total` — batas akun.
- `VERIFIKASI`: satuan/arti pasti kredit vs mata uang (akun dapat memakai
  kredit prabayar atau tagihan bulanan). Pesan UI memakai istilah "saldo
  kredit" dan menampilkan nilai apa adanya dari API, tanpa konversi.

Tidak ada endpoint "saldo uang" terpisah yang dipakai. Billing summary bulanan
(`GET /account/billing_summary/{YYYY}-{MM}`) tersedia tetapi ditandai
**deprecated** di dokumentasi; tidak dipakai.

---

## 2. Zone

`GET /zone`

```json
{ "zones": { "zone": [ { "id": "de-fra1", "description": "Germany, Frankfurt", "public": "yes" } ] } }
```

- Field yang dipakai: `id`, `description`, `public` (`yes`/`no`).
- Hanya zona `public == "yes"` yang ditampilkan untuk pembuatan VPS.

---

## 3. Plan

`GET /plan`

```json
{ "plans": { "plan": [ {
  "core_number": 1, "memory_amount": 1024, "name": "1xCPU-1GB",
  "public_traffic_out": 1024, "storage_size": 25, "storage_tier": "maxiops",
  "family": "general_purpose", "current_offering": "yes" } ] } }
```

- `name` dipakai sebagai nilai `server.plan` saat membuat VPS.
- `core_number` (int), `memory_amount` (MiB), `storage_size` (GiB),
  `storage_tier` (`maxiops`/`standard`/`hdd`), `public_traffic_out` (GB).
- `family`: `general_purpose | developer | cloud_native | gpu | starter | premium`
  — dipakai untuk pengelompokan di UI.
- `current_offering` (`yes`/`no`) — hanya plan `yes` yang ditawarkan untuk
  pembuatan baru. `VERIFIKASI`: apakah plan lama tetap bisa dipakai membuat
  server; aplikasi hanya menampilkan `current_offering == "yes"`.
- GPU plan punya `gpu_amount` dan `gpu_model`; aplikasi menandai plan GPU dan
  tidak membatasi, tetapi menampilkan peringatan biaya.
- Plan `custom` tidak didukung untuk pembuatan (butuh sales).
- **Tidak ada daftar plan hardcoded di kode.** Semua dari API.
- `VERIFIKASI`: ketersediaan plan per zone tidak diberikan oleh `/plan`
  (dokumentasi menyatakan "All plans are available in all zones but pricing
  may differ"). Ketersediaan nyata baru terlihat saat pembuatan; error 400/409
  dipetakan ke pesan "plan tidak tersedia di zone ini".

---

## 4. Template OS / storage publik

`GET /storage/template` (query opsional: `label`, `search`, `sort_by`,
`order_by`, `limit`, `offset`)

```json
{ "storages": { "storage": [ {
  "access": "public", "license": 0, "size": 3, "state": "online",
  "title": "Debian GNU/Linux 12 (Bookworm)",
  "type": "template", "uuid": "01000000-0000-4000-8000-0000200...",
  "template_type": "cloud-init" } ] } }
```

- Field yang dipakai: `uuid`, `title`, `size` (GiB minimum), `license`
  (biaya lisensi per jam; > 0 untuk Windows), `state`, `template_type`
  (`cloud-init`/`native`), `zone` bila ada.
- `access` harus `public`.
- **Tidak ada UUID template hardcoded.** UUID di contoh dokumentasi bukan
  konstanta yang boleh ditanam di kode.
- `VERIFIKASI`: sebagian respons template tidak memuat `zone` (contoh SDK
  resmi menunjukkan objek tanpa `zone`). Karena itu template dianggap global;
  bila `zone` ada, ia hanya ditampilkan sebagai informasi, tidak memfilter.

---

## 5. Harga

`GET /price` (query `zone` boleh diulang). Dokumentasi baru mendefinisikan
skema longgar (`prices.currency`, `prices.zone[]` berisi objek
`{amount, price}` per nama item). Bentuk nyata mengikuti SDK resmi:

```json
{ "prices": { "currency": "USD", "zone": [ {
  "name": "fi-hel1",
  "server_core":     { "amount": 1,    "price": 1.3 },
  "server_memory":   { "amount": 256,  "price": 0.45 },
  "storage_maxiops": { "amount": 1,    "price": 0.028 },
  "storage_ssd":     { "amount": 1,    "price": 0.05 },
  "storage_hdd":     { "amount": 1,    "price": 0.013 },
  "storage_template":{ "amount": 1,    "price": 0.028 },
  "ip_address":      { "amount": 1,    "price": 0.3 },
  "firewall":        { "amount": 1,    "price": 0.5 },
  "public_bandwidth_out": { "amount": 1, "price": 5 } } ] } }
```

- Setiap item `{amount, price}`. `price` adalah harga per `amount` unit,
  **per bulan** menurut dokumentasi lama; aplikasi MEMPERLAKUKANNYA sebagai
  harga bulanan dan menyebutnya "estimasi bulanan" (bukan tagihan pasti).
- `VERIFIKASI`: satuan waktu `price` (per jam vs per bulan) tidak dinyatakan
  tegas di dokumentasi baru. Asumsi bulanan diambil dari dokumentasi lama dan
  SDK; UI selalu menulis "estimasi" dan menyertakan catatan ini.
- **Bentuk lama masih dipakai di lapangan.** Contoh respons di SDK resmi
  (upcloud-python-api, `test/json_data/price.json`) menunjukkan zona TANPA
  kunci `name` dan memakai nama item lama (`ip_address`,
  `public_bandwidth_out`, `storage_ssd`). Skema baru memakai `prices.zone[]`
  berisi `{amount, price}` per item. Parser `PriceBook.from_api` karena itu:
  membaca `prices.currency`, menerima zona yang punya `name`, mengabaikan
  objek non-harga, dan menandai `degraded=True` bila ada zona tanpa `name`
  (estimasi lalu dikembalikan "tidak tersedia", bukan ditebak).
- Kunci harga yang dipakai aplikasi: `server_core`, `server_memory`,
  `storage_maxiops`, `storage_standard` (fallback `storage_ssd`),
  `storage_hdd`. Bila salah satu tidak ada untuk zone, estimasi =
  "tidak tersedia" beserta daftar komponen yang hilang.
- Nama item plan (`server_plan_1xCPU-1GB`, ...) **tidak dipakai** sebagai
  sumber harga karena tidak semua plan ada di `/price`. Harga plan dihitung:
  `core_number * server_core` + `(memory_amount / server_memory.amount) *
  server_memory.price` + `storage_size * storage_<tier>` +
  `license_per_hour * jam_per_bulan` (bila template berlisensi).
  `jam_per_bulan` tetap 730 (konstanta terdokumentasi, bukan harga).
- Bila item harga yang dibutuhkan tidak ada untuk zone tersebut, estimasi
  dikembalikan sebagai `None` + alasan "harga tidak tersedia untuk zone ini",
  bukan 0.

---

## 6. Cloud Server

### 6.1 Daftar

`GET /server` (query `limit` 1–1000, `offset`, `search`, `state`, `sort_by`,
`order_by`)

```json
{ "servers": { "server": [ {
  "uuid": "007bf7bd-...", "title": "Web 1", "hostname": "web1.example.com",
  "zone": "fi-hel1", "plan": "1xCPU-1GB", "state": "started",
  "core_number": "1", "memory_amount": "1024", "created": 1705320000,
  "license": "0", "tags": { "tag": [] }, "labels": { "label": [] } } ] } }
```

- `created` adalah **Unix epoch (integer detik)**, bukan string ISO.
- `core_number`/`memory_amount`/`license` bertipe string di respons.
- Daftar **tidak** memuat IP. IP diambil dari detail atau dari `GET /ip_address`.
  Aplikasi mengambil IP dari detail per server saat halaman detail dibuka, dan
  untuk tabel memakai endpoint detail secara terbatas (`VERIFIKASI`: tidak ada
  cara batch mengambil IP; untuk daftar >20 server tabel menampilkan IP hanya
  pada baris yang sudah di-cache, dan tombol "Muat IP" memicu permintaan detail).

### 6.2 Detail

`GET /server/{uuid}`

Field yang dipakai: `uuid, title, hostname, zone, plan, state, core_number,
memory_amount, created, license, ip_addresses.ip_address[] {address, access,
family}, storage_devices.storage_device[] {storage, storage_size,
storage_title, type, address}, firewall, tags, password` (password hanya pada
respons pembuatan), `progress` (persentase operasi saat `maintenance`).

`state`: `started | stopped | maintenance | error | pending_delete`.

### 6.3 Buat

`POST /server` → `202 Accepted` + objek `server` (detail).

Body minimal yang dipakai:

```json
{ "server": {
  "zone": "fi-hel1",
  "title": "Web 1",
  "hostname": "web1.example.com",
  "plan": "1xCPU-1GB",
  "metadata": "yes",
  "login_user": { "username": "root",
                  "ssh_keys": { "ssh_key": ["ssh-ed25519 AAAA... user@host"] } },
  "storage_devices": { "storage_device": [ {
      "action": "clone",
      "storage": "<uuid template dari /storage/template>",
      "size": 25,
      "tier": "maxiops",
      "title": "OS" } ] } } }
```

- Field wajib menurut skema: `title`, `zone`, `hostname`, `storage_devices`.
- Bila tanpa SSH key: `login_user.create_password = "yes"` (dan **tidak**
  boleh digabung dengan `ssh_keys` — skema `not` menolak keduanya sekaligus).
  Respons pembuatan memuat `password` satu kali.
- `storage_devices[].action = "clone"` dari UUID template; `size` >= ukuran
  template; `tier` mengikuti `storage_tier` plan.
- `metadata: "yes"` agar cloud-init berjalan (SSH key & hostname).
- `VERIFIKASI`: `username` login default berbeda per template; provider
  memakai `root` untuk template Linux cloud-init, dan `Administrator` untuk
  Windows. Bila template `template_type == "native"` atau berlisensi Windows,
  aplikasi memakai `Administrator` dan menampilkan catatan.
- Pembuatan **tidak di-retry otomatis**.

### 6.4 Aksi daya

| Aksi | Endpoint | Body | Catatan |
|---|---|---|---|
| Start | `POST /server/{uuid}/start` | `{"server": {"start_type": "async"}}` | 409 bila state tidak mendukung |
| Stop | `POST /server/{uuid}/stop` | `{"stop_server": {"stop_type": "soft", "timeout": "60"}}` | `timeout` string 1–600 |
| Restart | `POST /server/{uuid}/restart` | `{"restart_server": {"stop_type": "soft", "timeout": "60"}}` | —
| Hapus | `DELETE /server/{uuid}?storages=1&backups=delete` | — | hanya untuk server `stopped`; `storages=1` menghapus disk sekaligus |

- `backups=delete` hanya valid bila `storages` truthy (dokumentasi).
- Semua endpoint aksi mengembalikan objek `server` detail.

---

## 6.5 Alternatif plan `custom` (belum dipakai)

`GET /1.3/server_size` mengembalikan kombinasi core/memory yang tersedia untuk
plan `custom`:

```json
{ "server_sizes": { "server_size": [ { "core_number": "2", "memory_amount": "4096" } ] } }
```

Aplikasi **tidak** memakai plan `custom` (dokumentasi menyatakan hanya tersedia
untuk pelanggan baru melalui sales). Endpoint ini dicatat agar tidak dipakai
secara keliru sebagai daftar plan.

---

## 7. Batasan yang dipegang aplikasi

1. Tidak ada UUID (zone/plan/template) atau nama plan yang ditanam di kode.
2. Cache 1 jam (`UPCLOUD_CACHE_TTL_SECONDS`) untuk `/zone`, `/plan`,
   `/storage/template`, `/price`. Refresh paksa tersedia di halaman Pengaturan
   dan lewat tombol "Muat ulang data" (maksimal 1×/menit).
3. Retry hanya untuk GET (timeout, 429, 5xx, `UPCLOUD_MAX_RETRIES`), dengan
   backoff eksponensial + jitter.
4. Setiap 401 → `UpCloudAuthError` dengan instruksi periksa `.env`; token
   tidak pernah ditampilkan.
5. Setiap 402 → `UpCloudPaymentError` (saldo kurang).
6. Setiap 404 → `UpCloudNotFoundError` (sumber daya sudah tidak ada).
7. Setiap 409 saat aksi daya → `UpCloudConflictError` (state tidak mendukung).
8. Parameter `type` untuk `GET /storage` tidak didokumentasikan eksplisit pada
   spesifikasi baru (endpoint `/storage/{type}/{access}` adalah operasi
   terpisah). Aplikasi mengambil `GET /storage` tanpa filter `type` lalu
   menyaring `type == "normal"` di sisi aplikasi. **VERIFIKASI** saat uji
   nyata bila jumlah storage besar: gunakan `/storage/normal/private`.
