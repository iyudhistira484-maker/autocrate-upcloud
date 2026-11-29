# Tahap 7 — pengerasan rilis

Status: **404 test lulus, 1 dilewati**, `ruff` bersih, CI siap di GitHub Actions.
Dua bug nyata ditemukan dan diperbaiki pada tahap ini; keduanya tidak terlihat
oleh tes lama karena hanya muncul dengan konfigurasi produksi.

## 1. Yang dikerjakan

| Berkas | Isi |
|---|---|
| `.github/workflows/ci.yml` | tiga pekerjaan: `test` (pytest + ruff di Python 3.12), `image` (build Docker → jalankan container → probe `/healthz`, `/readyz`, `/login`, aset statis, non-root), `deploy-files` (tes berkas deploy, `docker compose config`, cek direktif systemd) |
| `app/web/deps.py` | `resolve_client_ip()`: IP klien diambil dari entri **paling kanan** `X-Forwarded-For`, divalidasi sebagai alamat IP |
| `app/web/app.py` | `/readyz` baru (menulis ke DB sungguhan), `/healthz` menyertakan versi, `APP_VERSION` 5 → 7 |
| `deploy/nginx.conf.example` | `$proxy_add_x_forwarded_for` → `$remote_addr` (menimpa, bukan menambah) |
| `deploy/Caddyfile.example` | komentar kontrak `header_up … {remote_host}` |
| `tests/web/test_proxy_ip.py` | 11 tes (unit + end-to-end rate limit) |
| `tests/core/test_ci_workflow.py` | 6 tes bentuk workflow |
| `tests/core/test_deploy_files.py` | +1 tes: berkas proxy tidak boleh menambah header |
| `tests/web/test_logs_settings.py` | +3 tes: `/healthz` tanpa rahasia, `/readyz` 200 dan 503 |

## 2. Bug yang ditemukan

### a. Rate limit login bisa dilewati lewat `X-Forwarded-For`

Setup: `TRUSTED_PROXY_HEADERS=true` (persis yang dianjurkan `INSTALL-UBUNTU.md`
saat memakai domain + TLS). Riwayat respons untuk 8 percobaan login gagal:

| Header `X-Forwarded-For` | Hasil sebelum perbaikan |
|---|---|
| tidak ada | `401 401 401 401 401 429 429` — diblokir pada percobaan ke-6 ✅ |
| `10.9.9.0..7, 203.0.113.5` (kiri diputar) | `401 × 8` — **tidak pernah diblokir** ❌ |

Penyebab: kode mengambil entri paling **kiri**, dan Nginx contoh memakai
`$proxy_add_x_forwarded_for` yang **menambahkan** header dari klien
(`<palsu-dari-klien>, <ip-asli>`). Jadi bagian yang dibaca aplikasi sepenuhnya
dikendalikan penyerang.

Perbaikan: `resolve_client_ip()` memakai entri paling **kanan** (alamat yang
dicatat proxy) dan menolak nilai yang bukan alamat IP; berkas contoh proxy
diubah menjadi menimpa header. Sesudah perbaikan, skenario yang sama menghasilkan
`401 401 401 401 401 429 429` seperti baseline — lihat
`tests/web/test_proxy_ip.py::test_memutar_header_tidak_melewati_rate_limit`.

Catatan: entri paling kanan benar bila aplikasi berada tepat **satu** lapis di
belakang proxy tepercaya, dan itu memang satu-satunya topologi yang didukung
(`docker-compose.yml` hanya membuka `127.0.0.1:8000`). Rantai dua proxy
(CDN → Caddy) butuh daftar proxy tepercaya, di luar cakupan tahap ini.

### b. `/readyz` dijanjikan dokumentasi tapi tidak ada

`docs/ARCHITECTURE.md` menyebut `/readyz` (DB dapat ditulis, cache API terisi),
namun rute itu tidak pernah dibuat dan tidak ada tes yang menangkapnya. Sekarang
`/readyz` ada dan benar-benar menguji tulis-hapus ke SQLite — `SELECT 1` saja
tidak cukup karena volume read-only atau disk penuh tetap lolos query baca.
`/healthz` sengaja tidak menyentuh DB maupun UpCloud (healthcheck yang memanggil
API berbayar bisa menghabiskan kuota dan memicu restart saat API lambat).

## 3. Mengapa CI, bukan hanya tes lokal

Celah terbesar dari Tahap 6: **image Docker belum pernah di-build** dan tidak ada
Docker di lingkungan pengembangan. Itu tidak bisa ditutup dengan tes Python:
kesalahan seperti `COPY` berkas yang tidak ada, user non-root yang salah, atau
venv yang tidak lengkap hanya muncul saat build. Pekerjaan `image` melakukan:

1. `docker build` (BuildKit, cache GHA),
2. `docker run` dengan env contoh di atas,
3. tunggu `/healthz`, lalu probe `/healthz`, `/readyz`, `/login` (termasuk token
   CSRF dan CSP tanpa `unsafe-inline`), semua aset statis 200, header `nosniff`
   dan `X-Frame-Options: DENY`,
4. `docker exec autocrate id -u` ≠ 0,
5. `docker logs` selalu dicetak agar kegagalan bisa didiagnosis dari log run.

CI tidak memakai rahasia repo sama sekali (dijaga oleh
`tests/core/test_ci_workflow.py`): seluruh tes memakai API palsu, dan hash
password di workflow adalah contoh yang sandinya tertulis di komentar.

## 4. Verifikasi

```bash
.venv/bin/pytest tests -q          # 404 passed, 1 skipped
.venv/bin/ruff check app scripts tests
```

Uji manual pada server lokal (mock UpCloud, `TRUSTED_PROXY_HEADERS=true`):

```text
sebelum : 401 401 401 401 401 401 401 401     (rate limit tidak pernah aktif)
sesudah : 401 401 401 401 401 429 429 429     (identik dengan tanpa header pemalsu)

GET /healthz -> {"status":"ok","version":"7","dry_run":true}
GET /readyz  -> 200 {"status":"ready","database":"ok","detail":"","version":"7"}
```

## 5. Batasan yang masih berlaku

- Workflow belum pernah dijalankan di GitHub (repo belum punya riwayat run CI);
  bentuk YAML dan perintahnya divalidasi secara lokal, langkah build image baru
  terbukti saat run pertama.
- Masih belum ada uji terhadap akun UpCloud nyata; tes integrasi tetap dilewati
  tanpa `UPCLOUD_API_TOKEN` + `UPCLOUD_LIVE_TEST=1`.
- Tampilan belum diperiksa di browser sungguhan; temuan CSP pada Tahap 6 berasal
  dari perbandingan header dengan markup.
- `ruff format` sengaja belum diterapkan (66 berkas akan berubah); yang dijaga
  adalah `ruff check`, bukan format seragam.
