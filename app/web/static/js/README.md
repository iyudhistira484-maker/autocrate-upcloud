# JavaScript dashboard

`app.js` (~220 baris, tanpa framework). Semua fitur punya jalur tanpa JS:
form tetap terkirim, halaman tetap terbaca, filter tetap memakai tombol Terapkan.

| Fitur | Penanda DOM |
|---|---|
| tema terang/gelap + `localStorage` | `[data-theme-toggle]` |
| salin IP/UUID | `[data-copy]` + `#toast` |
| dialog konfirmasi (ketik hostname) | `dialog.dialog`, `[data-confirm-text]`, `[data-submit-btn]` |
| anti klik ganda | submit form → `aria-busy="true"` + label "Memproses…" (`[data-no-lock]` untuk pengecualian) |
| filter otomatis | `[data-auto-submit]` |
| ringkasan biaya live | `[data-estimate-form]` → `POST /servers/estimate` ke `[data-cost-target]` |
| poll progres job | `[data-progress-key]`, `[data-progress-url]`, `[data-job-state]` |

Permintaan memakai `fetch` same-origin dengan header `HX-Request: true`, jadi
CSP `connect-src 'self'` cukup dan tidak ada CDN.
