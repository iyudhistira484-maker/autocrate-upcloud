# Halaman dashboard

Satu berkas per halaman, semuanya `extends "base.html"`. Variabel konteks diisi
oleh `page_context()` di `app/web/deps.py` plus data khusus halaman.

| Berkas | Rute | Isi |
|---|---|---|
| `servers_list.html` | `GET /` | tabel VPS: pencarian, filter status, sortir, paginasi; daftar ringkas di mobile |
| `server_create.html` | `GET /servers/new` | satu halaman: lokasi, plan, OS, storage, hostname, cara masuk, ringkasan biaya sticky |
| `server_job.html` | `GET /servers/jobs/{key}` | progres bertahap pembuatan/penghapusan + poll status |
| `server_detail.html` | `GET /servers/{uuid}` | IP/UUID dengan tombol salin, aksi daya, zona hapus terpisah |
| `presets.html` | `GET /presets` | daftar preset + aksi pakai/ubah/hapus |
| `preset_form.html` | `GET /presets/new`, `GET /presets/{id}/edit` | form preset (zone, plan, OS, storage, catatan) |
| `logs.html` | `GET /logs` | log hanya-tambah dengan filter aksi/status/aktor/periode |
| `settings.html` | `GET /settings` | status akun dan saldo, batas lokal, preferensi form, cache referensi |
| `login.html` | `GET /login` | form masuk (tanpa layout sidebar) |
| `error.html` | 403/404/500 | pesan sebab + langkah perbaikan |

Fragmen (bukan halaman penuh) ada di `app/web/templates/partials/`:
`cost_summary.html` (dipakai juga oleh `POST /servers/estimate`) dan
`job_status.html` (dipakai `GET /servers/jobs/{key}/status`).
