# Uji ke akun UpCloud nyata

Seluruh tes otomatis di repo ini memakai API palsu. Itu bagus untuk kecepatan dan
keamanan, tetapi tidak membuktikan satu hal: **apakah API UpCloud sungguhan
mengirim bentuk data yang kita duga.** Dokumen ini menjelaskan cara menutup celah
itu tanpa risiko biaya.

## 1. Aturan main

| Aturan | Alasan |
|---|---|
| Hanya operasi baca (`GET`) | Tidak ada server dibuat, tidak ada tagihan |
| Token cukup `read-only` | Buat token baru di Hub khusus untuk ini, lalu cabut setelah selesai |
| Jangan pernah menempel token di chat/issue | Token adalah kunci akun; bila bocor, siapa pun bisa membuat VPS |
| `DRY_RUN=true` wajib | Pengaman berlapis bila ada kode yang tidak sengaja menulis |

Drone `scripts/live_probe.py` menolak method selain GET dan tidak pernah
mencetak nilainya; `tests/core/test_live_probe.py` menjaga kedua janji itu.

## 2. Menjalankan

### a. Dari mesin sendiri (paling cepat)

```bash
export UPCLOUD_API_TOKEN=ucat_...        # token baca-saja
python -m scripts.live_probe                    # detail di layar
python -m scripts.live_probe --ringkas          # tanpa nilai: aman ditempel ke chat
python -m scripts.live_probe --write-report docs/LIVE-PROBE.md
```

Kode keluar `1` bila ada pemeriksaan yang tidak sesuai harapan, jadi bisa dipakai
di cron/CI.

#### Kalau hasilnya mau dikirim ke orang lain (atau ke chat)

Pakai `--ringkas`. Keluarannya **hanya nama pemeriksaan + status OK/CEK**,
tanpa satu pun nilai — tidak ada harga, jumlah server, ukuran disk, maupun
token. Contoh:

```
--- ringkasan aman untuk ditempel ---
waktu: 2026-12-02 06:10 UTC
hasil: 11/13 sesuai harapan
OK  zona terbaca
OK  plan terbaca
OK  template terbaca
CEK estimasi biaya server contoh (per bulan)
...
```

Yang perlu ditindaklanjuti hanya baris `CEK`. Kirimkan daftar baris `CEK` itu —
cukup untuk menelusuri penyebabnya, tanpa membocorkan isi akun Anda.

### b. Lewat GitHub Actions (tanpa membagikan token ke siapa pun)

1. Buat token baca-saja di <https://hub.upcloud.com/account/api-tokens>.
2. Repo → **Settings → Secrets and variables → Actions → New repository secret**,
   nama `UPCLOUD_API_TOKEN`.
3. Tab **Actions** → **Uji UpCloud nyata (manual)** → **Run workflow**.
4. Unduh artefak `live-probe` (laporan markdown) setelah selesai.
5. Cabut token di Hub bila sudah tidak dipakai.

Workflow ini `workflow_dispatch` saja — tidak pernah berjalan otomatis pada
push/PR, karena token tidak boleh tersedia bagi kode dari PR luar.

### c. Uji integrasi pytest

```bash
UPCLOUD_API_TOKEN=ucat_... UPCLOUD_LIVE_TEST=1 \
  python -m pytest tests/upcloud/test_integration_live.py -q -m integration
```

Tiga tes, semuanya baca-saja: akun/saldo, zona/plan/template/harga, daftar server.

## 3. Apa yang diperiksa drone

Setiap baris di laporan menjawab satu `VERIFIKASI` di
[`docs/UPCLOUD-API.md`](UPCLOUD-API.md):

| Pemeriksaan | Menjawab pertanyaan |
|---|---|
| `credits`, `credits_breakdown` | Apakah saldo terbaca sebagai angka, dan satuannya kredit vs mata uang? |
| `resource_limits` | Apakah `cores`/`memory`/`storage_total` benar-benar ada? |
| jumlah zone & plan | Apakah `public` dan `current_offering` ada dan bisa disaring? |
| plan termurah | Apakah `storage_tier` terisi (menentukan tier harga storage)? |
| template tanpa `zone` | Apakah asumsi "template global" benar di akun nyata? |
| template berlisensi | Apakah `license` > 0 muncul untuk Windows? |
| kunci item `/price` | Nama item apa yang benar-benar dikirim (`server_core`, `storage_maxiops`, `storage_ssd`, ...)? |
| `server_core` amount/price | Apakah `price` masuk akal sebagai harga **bulanan** (bukan per jam)? |
| detail server | Apakah IP, disk, dan state terbaca dari endpoint detail? |
| estimasi biaya | Apakah rantai zone→plan→template→harga menghasilkan angka? |

Pemeriksaan "asumsi `price` = per bulan" memakai rentang wajar: harga 1 core harus
di antara 0,5 dan 500 per bulan. Nilai jauh di bawah itu mengindikasikan harga per
jam, jauh di atas mengindikasikan satuan lain — keduanya ditandai `CEK`.

## 4. Hasil patokan (API palsu)

Dijalankan terhadap mock di `tests/fixtures/api` untuk memastikan drone bekerja
sebelum dipakai ke akun nyata:

```text
OK   saldo kredit (`credits`): 42.5
OK   batas resource (core/memori/storage): 64 / 524288 MiB / 40960 GB
OK   jumlah zone publik: 4 · jumlah plan: 4 · plan `current_offering=yes`: 3
OK   template tanpa field `zone`: 3/3      ← menegaskan asumsi template global
OK   kunci item harga: firewall, ip_address, public_bandwidth_out,
     server_core, server_memory, storage_hdd, storage_maxiops, storage_ssd
OK   `server_core` amount/price: 1 / 2.4    ← wajar sebagai harga bulanan
OK   estimasi biaya server contoh (per bulan): 7.5 USD
Semua pemeriksaan sesuai harapan.
```

Angka di atas berasal dari fixture, **bukan** dari akun nyata. Setelah menjalankan
drone dengan token asli, ganti bagian ini dengan keluaran sebenarnya
(`docs/LIVE-PROBE.md`) dan perbarui `VERIFIKASI` terkait di
[`docs/UPCLOUD-API.md`](UPCLOUD-API.md).

## 5. Bila ada yang gagal

| Gejala | Kemungkinan penyebab |
|---|---|
| `401` di semua panggilan | Token salah/cabut, atau memakai token sub-akun tanpa izin baca |
| `jumlah zone publik: 0` | Semua zone ditandai non-publik pada akun ini (langka) — aplikasi akan menampilkan galat |
| `kunci item harga` tanpa `server_core` | Bentuk `/price` berbeda dari dugaan → perbarui `PriceBook.from_api` |
| `asumsi price = per bulan: perlu dicek` | Satuan harga berbeda; **jangan** ubah UI tanpa memastikan ke dokumentasi UpCloud |
| `estimasi biaya ... tidak tersedia` | Zone/plan/template tidak berpasangan, atau item harga hilang |
