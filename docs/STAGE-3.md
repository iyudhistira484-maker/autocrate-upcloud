# Tahap 3 — Bot Telegram

Bot Telegram lengkap di atas `UpCloudService` yang sama dengan web nanti: tidak
ada logika UpCloud yang diduplikasi di handler. Semua teks Bahasa Indonesia,
angka teknis (IP, UUID, hostname, biaya) dalam monospace, maksimal 2 tombol per
baris, tanpa emoji dekoratif.

## Berkas

| Berkas | Isi |
|---|---|
| `app/bot/main.py` | `build_bot`, `build_dispatcher` (middleware + urutan router), `run_polling`, `run_webhook` |
| `app/bot/middleware.py` | `DependenciesMiddleware` (service, db, actor), `AllowedUsersMiddleware`, `ActivityMiddleware` |
| `app/bot/states.py` | `CreateFlow` (zone → plan → os → storage → hostname → ssh → confirm), `DeleteFlow`, `PresetFlow` |
| `app/bot/texts.py` | seluruh copy: prompt, ringkasan + estimasi biaya, login, daftar/detail, hapus, saldo, preset, pesan error |
| `app/bot/keyboards.py` | `_pair` memaksa ≤ 2 tombol/baris; menu, zone/plan/OS/storage/SSH, ringkasan, daftar, aksi server, hapus, preset |
| `app/bot/helpers.py` | `FlowContext`, `safe_answer`, `edit_or_send`, `log_action`, `find_plan`, `find_template` |
| `app/bot/handlers/common.py` | `/start`, `/help`, Batal, Kembali, menu utama |
| `app/bot/handlers/create.py` | `/create` + wizard, precheck saldo & kuota, progres bertahap, kirim IP + login sekali |
| `app/bot/handlers/servers.py` | `/list` (paginasi 6/halaman), detail, start/stop/restart, hapus 2 langkah |
| `app/bot/handlers/balance.py` | `/balance`: saldo, batas resource, peringatan di bawah minimum |
| `app/bot/handlers/presets.py` | `/presets`: pilih preset → hostname → SSH (bila perlu) → ringkasan + konfirmasi |
| `tests/bot/…` | 57 test integrasi lewat `Dispatcher.feed_update` dengan session Telegram palsu |

## Perintah

| Perintah | Perilaku |
|---|---|
| `/start` | menu utama (Buat VPS, Daftar, Preset, Saldo, Bantuan) |
| `/create` | wizard: zone → plan → OS → storage → hostname → SSH/password → ringkasan → konfirmasi |
| `/list` | daftar VPS + tombol detail; 6 per halaman |
| `/balance` | saldo kredit, batas resource, peringatan bila di bawah `MIN_CREDITS_REQUIRED` |
| `/presets` | buat dari preset tersimpan; konfirmasi tetap diminta |
| `/help` | ringkasan perintah dan mode DRY_RUN |

Setiap langkah punya tombol **Kembali** dan **Batal**; `/cancel` dan tombol Batal
selalu membersihkan state FSM.

## Keputusan penting

1. **Satu jalur pembuatan.** Wizard dan preset sama-sama berakhir di state
   `CreateFlow.confirm` dan memakai `service.create_server` dengan
   `begin_idempotent_action`, jadi klik ganda tidak pernah membuat dua server.
2. **Progres bertahap nyata.** Pesan progres diedit per tahap
   (precheck → POST → menunggu `started` → selesai) dengan langkah bertanda
   selesai/gagal. Tidak ada progress bar palsu.
3. **DRY_RUN default.** Ringkasan dan pesan sukses menyebut mode DRY_RUN secara
   eksplisit, termasuk saat menghapus.
4. **Password sekali tampil.** Bila pembuatan mengembalikan password, hanya pesan
   sukses yang memuatnya; tidak ditulis ke log maupun database (dijaga test
   kebocoran rahasia).
5. **Allowlist di depan.** `AllowedUsersMiddleware` menolak user lain sebelum
   handler/FSM berjalan; pesan penolakan tidak membocorkan apa pun.
6. **Hapus dua langkah.** Tombol hapus → peringatan konsekuensi → ketik hostname
   persis; salah ketik tidak menghapus apa pun.
7. **Preset tidak menipu.** Bila `DEFAULT_SSH_PUBLIC_KEY` kosong, preset meminta
   SSH key (atau password sementara), bukan gagal dengan pesan "perbarui preset".
   Preset kedaluwarsa (zone/plan/template hilang) menjelaskan penyebab + solusi.
8. **Paginasi jujur.** Daftar lebih dari 6 VPS menampilkan `Halaman n/m` dan
   tombol Sebelumnya/Berikutnya; teks hanya memuat isi halaman aktif.

## Bug yang ditemukan lewat test integrasi

| Temuan | Perbaikan |
|---|---|
| `validate_storage_size` dipakai tanpa diimpor di `handlers/create.py` | impor diperbaiki |
| `_run_creation` menghitung `chat_id` dari `target.chat.id` yang `None` pada callback | ambil dari `from_user.id`, fallback `chat.id` |
| Edit progres gagal senyap → pembuatan sukses tampak berhenti | fallback `answer` + log peringatan |
| Konfirmasi "sudah diproses" memakai `edit_or_send` pada callback tanpa chat | kirim pesan baru dengan petunjuk `/list` |
| Pesan SSH key "panjang data tidak wajar" | diganti "tidak valid: bagian base64 terlalu pendek atau terlalu panjang" |
| `PresetFlow` langsung gagal saat key default kosong | state `PresetFlow.ssh` + tombol password |
| `/list` tidak bisa membedakan halaman | `server_list(page=, per_page=)` + label halaman |
| `/balance` tidak memperingatkan saldo di bawah minimum | baris peringatan + nilai `MIN_CREDITS_REQUIRED` |
| `iter_all_pages` palsu mengabaikan error yang disiapkan | `FakeClient` melempar `raises` (paritas dengan client nyata) |

## Cara verifikasi

```bash
python -m pytest tests/bot -q          # 57 test alur bot
python -m pytest -q                    # 229 passed, 1 skipped
python -m ruff check app tests scripts
python scripts/smoke_dry_run.py
```

Test bot memakai `Dispatcher.feed_update` sungguhan dengan session Telegram
palsu (`RecordingSession`), jadi middleware, filter command, FSM, dan pemanggilan
API Telegram ikut teruji — bukan handler yang dipanggil langsung. Tidak ada
jaringan dan tidak ada token nyata.

## Batas pengujian

- Belum diuji terhadap Telegram nyata (butuh token bot). Format HTML sudah
  diuji terhadap copy akhir; `parse_mode=HTML` disetel sekali di `build_bot`.
- Polling tidak dijalankan di test; `build_dispatcher` yang dipakai sama dengan
  `run_polling`/webhook pada Tahap 6.
- Webhook belum diaktifkan: `TELEGRAM_USE_WEBHOOK` baru dipakai Tahap 6.
