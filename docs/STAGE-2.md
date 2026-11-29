# Tahap 2 — Client UpCloud + unit test dengan mock

Ringkasan apa yang dibangun, keputusan yang diambil, dan cara memverifikasi.
Lihat `docs/ARCHITECTURE.md` untuk aturan yang mengikat dan
`docs/UPCLOUD-API.md` untuk kontrak API.

## Berkas yang ditambahkan

| Berkas | Isi |
|---|---|
| `app/core/config.py` | `Settings` (pydantic-settings), validasi, turunan (`upcloud_token`, `cookie_secure`, `default_ssh_keys`), `startup_problems()`, `secrets_for_redaction()` |
| `app/core/errors.py` | hierarki `AppError` dan `UpCloud*Error`, `error_from_response()` |
| `app/core/logging.py` | format log + `SecretRedactionFilter` (Bearer, `ucat_…`, token bot, `KUNCI=nilai`, traceback) |
| `app/core/validation.py` | hostname RFC 1123, SSH public key, ukuran storage, UUID v4, zone/plan/title/preset |
| `app/core/formatting.py` | mata uang `id-ID`, tanggal WIB/WITA/WIT, ukuran, durasi, label status |
| `app/upcloud/models.py` | normalisasi respons: `AccountInfo`, `Zone`, `Plan`, `Template`, `PriceBook`, `ServerSummary`, `ServerDetail`, `StorageSummary` |
| `app/upcloud/client.py` | httpx async: Bearer, timeout, retry GET-only + backoff+jitter, `iter_all_pages` |
| `app/upcloud/cache.py` | `TTLCache` asyncio, satu loader per kunci |
| `app/upcloud/dry_run.py` | VPS virtual in-memory (`dry-…`, IP `203.0.113.0/24`) |
| `app/upcloud/service.py` | `UpCloudService`: referensi, estimasi, precheck, create, aksi daya, wait, destroy |
| `tests/…` | 172 test (client, cache, models, service, validation, formatting, errors, logging, config) |
| `tests/fixtures/api/*.json` | fixture bentuk respons terdokumentasi (ID sintetis) |
| `tests/upcloud/test_integration_live.py` | 3 uji baca opsional ke API nyata (di-skip by default) |
| `scripts/smoke_dry_run.py` | alur end-to-end dengan `respx` sebagai pengganti UpCloud |

## Keputusan penting

1. **Retry hanya GET.** `post`/`put`/`delete` default `retry=False`; client
   menolak mengulang non-GET bahkan bila diminta. Diuji
   (`test_post_tidak_pernah_diulang`).
2. **Pembuatan tidak buta.** Bila `POST /server` error, service mencari server
   dengan hostname sama sebelum memberi tahu pengguna. Tidak ada percobaan
   kedua otomatis.
3. **Password sekali pakai.** `CreateResult.one_time_password` membawa password
   dari respons pembuatan; objek `ServerDetail` yang naik ke lapisan atas sudah
   dibersihkan (diuji).
4. **Estimasi tidak menebak.** Bila item harga zone tidak ada, hasil
   `monthly_total=None` + alasan. Tidak pernah 0.
5. **Hapus berurutan.** `stop` (soft, timeout 60) → polling `stopped` →
   `DELETE ?storages=1&backups=delete`. Bila polling timeout, DELETE tidak
   dijalankan (diuji dengan `state_timeout_seconds`).
6. **Hindari race.** `_power_action` menerima detail yang sudah dibaca
   pemanggil (`current=`), jadi penghapusan memakai status yang sama dengan
   yang dipakai untuk memutuskan stop.
7. **Tier storage dari plan.** Bug awal (hardcoded `maxiops`) ditemukan oleh
   lint dan diperbaiki; sekarang ada test khusus.

## Bug yang ditemukan dan diperbaiki saat pengujian

| Temuan | Perbaikan |
|---|---|
| `wait_for_state(timeout=…)` ambigu: nilai 0.01 dianggap "sudah lewat" | parameter diganti `timeout_seconds`, `interval` dipisah; `poll_interval` bisa diatur saat konstruksi |
| Penghapusan memakai status basi → `stop` ditolak karena detail yang dibaca polling berbeda | `_power_action(current=…)` |
| `tier` storage hardcoded `maxiops` | mengikuti `plan.storage_tier` + test |
| Plan default dipilih dari urutan abjad family (`CLOUDNATIVE-…`) | plan `general_purpose` termurah dari data API |
| Key cache referensi tidak konsisten antar modul | nama tetap: `account`, `zones`, `plans`, `templates`, `prices` |

## Cara verifikasi

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # 172 passed, tanpa jaringan
.venv/bin/python -m ruff check app tests scripts
.venv/bin/python -m scripts.smoke_dry_run
```

Uji ke akun nyata (hanya GET):

```bash
UPCLOUD_API_TOKEN=ucat_… UPCLOUD_LIVE_TEST=1 .venv/bin/python -m pytest -m integration -q
```

## Belum diuji

- **Panggilan tulis ke UpCloud nyata.** Semua uji tulis memakai `respx` /
  `FakeClient`. Karena `DRY_RUN=true` default, tidak ada server nyata yang
  dibuat. Perilaku 409/402/403 nyata perlu dicoba sekali dengan
  `DRY_RUN=false` pada akun percobaan.
- **Satuan harga.** Estimasi bulanan mengasumsikan `price` per bulan
  (`VERIFIKASI` di `docs/UPCLOUD-API.md`); bandingkan dengan tagihan satu bulan
  sebelum dipakai sebagai acuan biaya.
- **Username login per template.** `root`/`Administrator` adalah asumsi
  terdokumentasi; belum diverifikasi ke setiap template.

## Yang belum ada (tahap berikutnya)

- `app/db` (model, repository, log aktivitas, idempotency persist) — dipakai
  Tahap 3 untuk log bot dan Tahap 5 untuk halaman Log.
- Bot Telegram (Tahap 3) dan web dashboard (Tahap 4-5).
