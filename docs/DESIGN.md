# Tahap 4 — Design token, komponen, dan sketsa layout

Dokumen ini adalah **kontrak visual** untuk Tahap 5. Tidak ada kode di sini;
Tahap 5 hanya menerjemahkan tabel di bawah menjadi CSS variable dan template.
Bila ada nilai yang tidak ada di dokumen ini, nilainya belum disetujui.

Semua angka kontras dihitung dengan rumus WCAG 2.1 (relative luminance),
bukan perkiraan.

---

## 1. Prinsip

1. **Tenang dan netral.** Latar netral sejuk, satu aksen saja (indigo-violet
   PiuVps), ditambah satu gradien merek yang dipakai **hanya** pada identitas:
   logo, kata "Vps", garis atas blok ajakan, dan sorotan sidebar. Warna status
   hanya untuk status, selalu disertai teks.
2. **Padat tapi lapang.** Tabel adalah wujud utama data. Baris 44px di desktop,
   kontrol 36px, jarak antar-blok 16/24px.
3. **Angka bisa dibandingkan.** Semua angka pakai `font-variant-numeric:
   tabular-nums`, rata kanan. Hostname, IP, UUID, dan biaya pakai IBM Plex Mono.
4. **Kedalaman tanpa hiasan.** Bayangan berlapis (`--shadow-1/2/3`) dipakai
   pada panel, sidebar, dan tombol utama untuk memisahkan lapisan — bukan untuk
   membuat kartu melayang. Tetap tanpa glassmorphism, blob, animasi masuk, atau
   kartu untuk segala hal.
5. **Kejelasan mengalahkan estetika.** Setiap error menyebut penyebab dan cara
   memperbaiki. Setiap loading punya bentuk dan teks.

### Yang dilarang (checklist review Tahap 5)

- [ ] gradien **selain** `--brand-grad` (dan `--brand-grad` hanya di logo,
      kata "Vps", garis atas `.callout-start`, serta sorotan sidebar)
- [ ] glassmorphism, glow, blob dekoratif
- [ ] hero/marketing copy, slogan
- [ ] emoji sebagai ikon
- [ ] stat card besar, grafik, data palsu
- [ ] `--radius-pill` di luar badge dan langkah bernomor
- [ ] `--radius-xl` di luar dialog
- [ ] membungkus semua hal dalam kartu
- [ ] animasi masuk, hover yang mengambang
- [ ] tampilan default Tailwind/shadcn (warna `slate`, radius `rounded-lg`,
      shadow bawaan)

---

## 2. Token warna

Pola: **light** dan **dark** punya nama token sama, nilai berbeda. Komponen
hanya boleh memakai nama token, tidak pernah nilai hex langsung.

### 2.1 Netral & permukaan

| Token | Light | Dark | Pemakaian |
|---|---|---|---|
| `--bg` | `#F7F7F5` | `#121312` | latar halaman |
| `--surface` | `#FFFFFF` | `#191A18` | panel, tabel, form |
| `--surface-sunken` | `#EFEFEC` | `#0E0F0E` | area kode, header tabel, latar sidebar |
| `--surface-hover` | `#F2F2EF` | `#202220` | hover baris/tombol sekunder |
| `--surface-selected` | `#F0F2FB` | `#1D2130` | baris terpilih, item nav aktif |
| `--border` | `#DBDBD5` | `#2C2E2A` | garis 1px pemisah biasa |
| `--border-strong` | `#8A8D85` | `#6B6F66` | border input, garis fokus tabel, pemisah tegas (kontras ≥3:1) |
| `--text` | `#1B1C1A` | `#ECECE7` | teks utama |
| `--text-muted` | `#5A5D56` | `#A6A9A0` | label, keterangan, meta |
| `--text-subtle` | `#676A62` | `#8A8D84` | placeholder, teks non-esensial |

### 2.2 Aksen (satu-satunya warna non-status)

| Token | Light | Dark | Pemakaian |
|---|---|---|---|
| `--accent` | `#3B49BE` | `#9AA6EE` | teks tautan, ikon aktif, garis fokus |
| `--accent-solid` | `#3B49BE` | `#3B49BE` | latar tombol primer (teks putih) |
| `--accent-solid-hover` | `#2F3B9C` | `#4A5AD6` | hover tombol primer |
| `--accent-solid-active` | `#28328A` | `#3B49BE` | active tombol primer |
| `--accent-soft` | `#EEF0FC` | `#1D2130` | latar tombol kuiet/terpilih |
| `--accent-soft-border` | `#DDE1F8` | `#2B3350` | border item terpilih |
| `--on-accent` | `#FFFFFF` | `#FFFFFF` | teks di atas `--accent-solid` |

Catatan: `--accent` dan `--accent-solid` sengaja dipisah karena teks aksen di
mode gelap butuh versi terang (`#9AA6EE`), sedangkan tombol solid tetap butuh
latar gelap agar teks putih terbaca.

### 2.3 Status

Setiap status punya `{fg, bg, border}` dan **selalu** tampil bersama teks.
Tidak pernah hanya titik warna.

| Status | Light fg | Light bg | Light border | Dark fg | Dark bg | Dark border |
|---|---|---|---|---|---|---|
| `success` | `#1F6B45` | `#E8F3EC` | `#C6DFD1` | `#5FBF8C` | `#12251B` | `#24402F` |
| `warning` | `#8A5300` | `#FAF0DE` | `#EBD5B0` | `#E0A55A` | `#251B0D` | `#43321B` |
| `danger` | `#A32B21` | `#FCEBEA` | `#F0C9C5` | `#F08A80` | `#2A1614` | `#4A2622` |
| `info` | `#2F3B9C` | `#EEF0FC` | `#DDE1F8` | `#9AA6EE` | `#1D2130` | `#2B3350` |
| `neutral` | `#5A5D56` | `#EFEFEC` | `#DBDBD5` | `#A6A9A0` | `#202220` | `#2C2E2A` |

Tombol destruktif memakai pasangan solid terpisah (teks putih):

| Token | Light | Dark | Pemakaian |
|---|---|---|---|
| `--danger-solid` | `#A32B21` | `#A32B21` | latar tombol "Hapus permanen" |
| `--danger-solid-hover` | `#8F2419` | `#B2352A` | hover |
| `--danger-solid-active` | `#7C1E15` | `#8F2419` | active |
| `--on-danger` | `#FFFFFF` | `#FFFFFF` | teks di atas tombol danger |

### 2.4 Hasil verifikasi kontras

| Pasangan | Rasio | Syarat | Hasil |
|---|---|---|---|
| `--text` / `--bg` | 15.95 | ≥4.5 | lulus |
| `--text` / `--surface` | 17.11 | ≥4.5 | lulus |
| `--text-muted` / `--bg` | 6.25 | ≥4.5 | lulus |
| `--text-muted` / `--surface` | 6.70 | ≥4.5 | lulus |
| `--text-subtle` / `--surface` | 5.51 | ≥4.5 | lulus |
| `--text-subtle` / `--surface-sunken` | 4.78 | ≥4.5 | lulus |
| `--on-accent` / `--accent-solid` (light) | 7.29 | ≥4.5 | lulus |
| `--accent` / `--surface` (light) | 7.29 | ≥4.5 | lulus |
| `--accent` / `--surface` (dark) | 7.54 | ≥4.5 | lulus |
| `--on-accent` / `--accent-solid` (dark) | 7.29 | ≥4.5 | lulus |
| success fg / success bg | 5.69 | ≥4.5 | lulus |
| warning fg / warning bg | 5.60 | ≥4.5 | lulus |
| danger fg / danger bg | 6.23 | ≥4.5 | lulus |
| status dark fg / dark bg (min dari 4) | 7.07 | ≥4.5 | lulus |
| `--border-strong` / `--surface` (light) | 3.37 | ≥3.0 | lulus |
| `--border-strong` / `--surface` (dark) | 3.40 | ≥3.0 | lulus |
| ring fokus `#3B49BE` / `--bg` | 6.79 | ≥3.0 | lulus |
| ring fokus `#9AA6EE` / `--bg` (dark) | 8.04 | ≥3.0 | lulus |
| `--on-danger` / `--danger-solid` | 7.18 | ≥4.5 | lulus |
| `--on-danger` / `--danger-solid-hover` (light) | 8.63 | ≥4.5 | lulus |
| `--on-danger` / `--danger-solid-hover` (dark) | 6.11 | ≥4.5 | lulus |
| `--on-accent` / `--accent-solid-active` | 10.97 | ≥4.5 | lulus |
| `--on-accent` / `--accent-solid-hover` (dark) | 5.64 | ≥4.5 | lulus |
| `--text` / `--surface-selected` (dark) | 13.50 | ≥4.5 | lulus |
| `--accent` / `--surface-selected` (light, garis terpilih) | 6.52 | ≥3.0 | lulus |

`--border` biasa hanya 1.3–1.4:1 — memang dekoratif, jadi **tidak boleh** menjadi
satu-satunya penanda state. State wajib memakai `--border-strong` + warna/teks.

---

## 3. Tipografi

Font: **IBM Plex Sans** (UI) dan **IBM Plex Mono** (data teknis). Disajikan
self-hosted (woff2) agar tidak ada request ke pihak ketiga; fallback
`system-ui, sans-serif` dan `ui-monospace, monospace`.

| Token | Ukuran | Line-height | Berat | Pemakaian |
|---|---|---|---|---|
| `--text-lg` | 20px | 28px | 600 | judul halaman |
| `--text-md` | 16px | 24px | 600 | judul seksi, judul kartu, angka utama |
| `--text-base` | 14px | 20px | 400 / 600 | teks isi, tabel, label tombol |
| `--text-sm` | 12px | 16px | 400 | meta, keterangan, header tabel |

Aturan:

- Hanya 4 ukuran dan 2 berat (400, 600). Tidak ada 500/700, tidak ada heading
  dekoratif.
- Angka: `font-variant-numeric: tabular-nums` untuk semua biaya, ukuran, jumlah.
- Data teknis (hostname, IP, UUID, zone, plan) memakai `--font-mono` dengan
  ukuran `--text-base`/`--text-sm`; UUID panjang boleh dipotong 8 karakter
  + tombol salin nilai penuh.
- Paragraf penjelas maksimum 68ch.

---

## 4. Spacing, radius, garis, bayangan, gerak

| Token | Nilai | Pemakaian |
|---|---|---|
| `--space-1` | 4px | jarak ikon–teks |
| `--space-2` | 8px | padding dalam kontrol kecil |
| `--space-3` | 12px | gap antar-field |
| `--space-4` | 16px | padding sel tabel, jarak blok |
| `--space-5` | 24px | padding panel, jarak seksi |
| `--space-6` | 32px | jarak antar-seksi halaman |
| `--space-7` | 48px | jarak blok besar / sebelum aksi destruktif |

| Token | Nilai | Catatan |
|---|---|---|
| `--radius-sm` | 6px | input, tombol, badge, item navigasi |
| `--radius-md` | 10px | grup kontrol, kotak kecil |
| `--radius-lg` | 14px | panel, tabel, blok ajakan |
| `--radius-xl` | 20px | dialog |
| `--radius-pill` | 999px | badge status + nomor langkah `.start-steps` |
| `--border-width` | 1px | semua garis; border tabel hanya horizontal |
| `--shadow-overlay` | `0 8px 24px rgb(0 0 0 / 0.12)` | dialog & dropdown |
| `--shadow-1` | 2 lapis sangat tipis | panel, tombol utama |
| `--shadow-2` | 2 lapis sedang | sidebar ajakan, blok ajakan |
| `--shadow-3` | 2 lapis dalam + kontak | dialog besar |
| `--halo` | gradien radial 18% | satu sorotan di atas sidebar |
| `--brand-grad` | `135deg` ungu → teal | **hanya** identitas merek |
| `--focus-ring` | `0 0 0 2px var(--surface), 0 0 0 4px var(--accent)` | fokus keyboard, offset 2px |
| `--duration-fast` | 120ms | transisi warna/border |
| `--ease` | `cubic-bezier(.2,0,0,1)` | tidak ada animasi masuk |

`prefers-reduced-motion: reduce` → semua transisi 0ms; tidak ada spinner
berputar cepat (progress memakai teks tahap + bar tipis 2px).

Ukuran kontrol: **36px** tinggi di desktop (≥1024px), **44px** di layar sentuh
(≤1023px). Sel tabel 44px; baris padat 40px pada mode "padat" hanya jika nanti
dibutuhkan.

Z-index: `--z-sticky: 10`, `--z-nav: 20`, `--z-dropdown: 30`, `--z-dialog: 40`,
`--z-toast: 50`.

---

## 5. Daftar komponen

Setiap komponen wajib punya state: **default, hover, focus-visible, active,
disabled, loading, error** (bila relevan), plus tampilan light/dark.

| # | Komponen | Anatomi & aturan |
|---|---|---|
| C01 | **App shell** | Sidebar 232px (≥1024px) berisi nama aplikasi, nav 4 item (Server, Preset, Log, Pengaturan) + status DRY_RUN di kaki sidebar. Topbar 56px: breadcrumb halaman, tema toggle, menu akun (keluar). Di <1024px: topbar + menu nav horizontal yang bisa digulir, tanpa drawer animasi. |
| C02 | **Page header** | Judul `--text-lg` + satu kalimat konteks `--text-muted` (opsional), satu aksi primer di kanan (mis. "Buat VPS"). Di <768px aksi primer pindah ke bawah judul, lebar penuh. |
| C03 | **Button** | Varian: `primary` (latar `--accent-solid`), `secondary` (surface + border `--border-strong`), `quiet` (tanpa border, teks aksen), `danger` (latar `--danger-solid`). Ikon Lucide 16px opsional di kiri. Label = kata kerja ("Buat VPS", "Hentikan", "Hapus permanen"). Loading: label diganti teks progres ("Membuat…"), tombol `disabled`, lebar tetap. |
| C04 | **Icon button** | 36px (44px mobile), hanya untuk aksi jelas (salin, tutup dialog, toggle tema); wajib `aria-label` + `title`. |
| C05 | **Field** | Label 12px `--text-muted` di atas, kontrol 36/44px, hint 12px, error 12px `--danger` + ikon peringatan. `aria-describedby` menghubungkan hint/error. Border `--border-strong`; fokus = `--focus-ring`; error = border & teks `--danger`; disabled = `--surface-sunken` + `--text-subtle`. |
| C06 | **Select** | Sama seperti field, dengan chevron 16px; dikelompokkan `optgroup` untuk family plan. Pencarian tidak perlu untuk <50 opsi; plan difilter lewat filter family. |
| C07 | **Textarea** | Untuk SSH key (multi-baris, mono, 4 baris). |
| C08 | **Checkbox / radio** | 16px, label 14px, area klik satu baris. Radio untuk storage tier. |
| C09 | **Search input** | Ikon cari kiri, tombol bersihkan kanan (muncul bila ada isi), placeholder "Cari nama atau IP". Debounce 250ms, hasil lewat HTMX ke tabel. |
| C10 | **Filter & sort** | Baris kontrol di atas tabel: search, select status, select zone, menu urut (Nama, Status, Biaya). Semua tersimpan di query string (`?q=&status=&zone=&sort=`), bertahan saat reload, tombol "Reset" muncul bila filter aktif. |
| C11 | **Table** | Header `--surface-sunken`, teks 12px `--text-muted`, kolom sortable menampilkan panah 12px. Kolom: Nama (mono hostname + judul), Status, IP, Zone, Plan, Biaya/bln (rata kanan), Aksi (rata kanan). Baris hover `--surface-hover`, baris terpilih `--surface-selected` + border kiri 2px aksen. Angka rata kanan + tabular. |
| C12 | **Table → mobile** | <768px tabel berubah menjadi daftar baris dua tingkat: baris 1 nama + status, baris 2 `IP · zone · plan`, baris 3 biaya + tombol aksi. Tidak ada scroll horizontal. |
| C13 | **Status badge** | Teks + titik 6px (atau ikon Lucide kecil) dengan warna status. Label: `Berjalan`, `Berhenti`, `Memulai`, `Menghentikan`, `Memulai ulang`, `Maintenance`, `Error`, `Menghapus`. Tidak ada singkatan tanpa penjelasan. |
| C14 | **Cost summary** | Panel sticky di kanan (≥1024px) / di bawah form (<1024px): rincian per baris (CPU, Memori, Storage) rata kanan, garis 1px sebelum total, total `--text-md` 600, catatan kecil "Estimasi dari /price UpCloud, bukan tagihan final" dan badge DRY_RUN bila aktif. Saat data harga belum ada: teks "Menghitung biaya…" lalu isi; saat tidak tersedia: alasan + tautan retry. |
| C15 | **Alert banner** | 4 varian (info/success/warning/danger). Struktur: judul 600 + satu kalimat penyebab + satu kalimat solusi + aksi opsional. Ikon Lucide 16px. Tidak bisa ditutup bila error memblokir aksi. |
| C16 | **Inline field error** | Bagian dari C05, bukan toast. Fokus otomatis ke field pertama yang error setelah submit gagal. |
| C17 | **Dialog konfirmasi** | Lebar 440px, judul = aksi ("Hapus VPS?"), isi menyebut konsekuensi konkret (nama + UUID + "storage ikut terhapus"), tombol `danger` di kanan, `Batal` di kiri, fokus awal di `Batal`. Untuk hapus: ketik hostname dulu (input wajib cocok) → tombol baru aktif. `Esc` menutup, fokus kembali ke pemicu. |
| C18 | **Pagination** | Kiri: "1–20 dari 137", kanan: tombol Sebelumnya/Berikutnya + nomor halaman aktif. Ukuran 36/44px. Disabled di ujung. |
| C19 | **Empty state** | Judul 600 + satu kalimat + satu aksi. Contoh: "Belum ada VPS. Buat yang pertama." + tombol "Buat VPS". Bila kosong karena filter: "Tidak ada VPS cocok filter ini." + "Reset filter". |
| C20 | **Loading tabel** | 5 baris skeleton abu-abu (bukan spinner besar), `aria-busy="true"`; setelah 10 detik berubah menjadi banner "UpCloud lambat merespons…" + tombol Coba lagi. |
| C21 | **Staged progress** | Untuk operasi panjang (buat, hapus): daftar tahap dengan status (menunggu/proses/selesai/gagal) + waktu, mis. `1 Memeriksa kuota — selesai`, `2 Meminta server ke UpCloud — selesai`, `3 Menunggu status started — berjalan (12s)`. Bar tipis 2px di atas daftar. Tidak ada animasi palsu: tiap tahap diubah server-side (HTMX poll 1s). |
| C22 | **Mono value + copy** | Nilai mono dalam kotak `--surface-sunken` + tombol salin 28px; setelah disalin tombol berubah "Tersalin" 2 detik (aria-live polite). Untuk IP dan UUID. |
| C23 | **Tabs (detail)** | Ringkasan / Storage / Log server. Garis bawah 2px aksen untuk tab aktif, tanpa pil. URL memakai `?tab=`. |
| C24 | **Deskripsi (dl)** | Kunci `--text-muted` 12px, nilai 14px; baris 36px; dua kolom di desktop, satu kolom di mobile. Tidak memakai tabel. |
| C25 | **Log row** | Waktu (mono, WIB) · aktor · aksi (label manusiawi) · target (mono) · status badge · pesan. Baris 44px, pembatas horizontal. Di mobile menjadi 3 baris. |
| C26 | **Theme toggle** | Ikon matahari/bulan 36px, `aria-pressed`, menyimpan pilihan di `localStorage` + `prefers-color-scheme` sebagai default, tanpa flash (kelas di `<html>` disetel inline di `<head>`). |
| C27 | **Toast** | Hanya untuk hasil aksi singkat (tersalin, preset disimpan). 1 baris, 4 detik, `aria-live=polite`, maksimal satu pada satu waktu. Error tidak pernah hanya toast. |
| C28 | **Login form** | Kolom username + password + tombol "Masuk". Pesan galat generik, hitungan sisa percobaan disebut (mis. "Coba lagi dalam 30 detik"), `autocomplete` benar, tidak ada tautan "lupa password". |
| C29 | **Error page** | Kode status + kalimat penyebab + cara perbaiki + tombol kembali. Untuk 403 CSRF: "Sesi kedaluwarsa. Muat ulang halaman lalu coba lagi." |

Ikon: hanya **Lucide** (inline SVG, 16px, `stroke-width: 1.5`), dan hanya bila
menambah makna (cari, salin, peringatan, matahari/bulan). Tidak ada ikon
dekoratif di judul.

---

## 6. Sketsa layout

Keterangan: `[ ]` = kontrol/panel, `·` = teks meta, `▸` = tombol aksi.

### 6.1 Server — daftar (`/`)

**1440px**

```
┌──────────────┬──────────────────────────────────────────────────────────────────────────┐
│ autocrate    │ Server                                    ▸ Buat VPS        ◐  admin ▾   │
│ upcloud      ├──────────────────────────────────────────────────────────────────────────┤
│              │ 5 VPS · 5 batas · bulan ini USD 37,50                                    │
│ ▸ Server     │ ┌──────────────────────────────────────────────────────────────────────┐ │
│   Preset     │ │ [⌕ Cari nama atau IP   ]  [Status ▾] [Zone ▾] [Urut ▾]  Reset        │ │
│   Log        │ ├──────────────────────────────────────────────────────────────────────┤ │
│   Pengaturan │ │ NAMA                STATUS      IP              ZONE    PLAN    BIAYA │ │
│              │ ├──────────────────────────────────────────────────────────────────────┤ │
│              │ │ web-1.example.com   ● Berjalan  203.0.113.20   fi-hel1 1xCPU   USD 7,50│ │
│              │ │ · web-1                             ⧉                        -1GB      ▸    │ │
│              │ │ db-1.example.com    ○ Berhenti  203.0.113.21   fi-hel1 2xCPU  USD 15,00│ │
│              │ │ · db-1                                                       -2GB     ▸   │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │  1–2 dari 2                                        ◂ Sebelumnya  Berikutnya ▸│
│              │                                                                          │
│ DRY_RUN      │                                                                          │
└──────────────┴──────────────────────────────────────────────────────────────────────────┘
```

Sortir default: nama A→Z. Kolom Status/IP/Zone/Plan dapat diurutkan; kolom
Aksi tidak. `▸` di kolom aksi membuka menu: Detail, Mulai/Hentikan, Mulai ulang,
Hapus.

**768px**: sidebar hilang menjadi nav horizontal di bawah topbar; biaya turun ke
baris kedua tiap sel; tombol "Buat VPS" lebar penuh di bawah judul.

**360px**

```
┌────────────────────────────────┐
│ autocrate-upcloud     ◐   ☰    │
│ Server                         │
│ ▸ Buat VPS                     │
│ [⌕ Cari           ] [Filter ▾] │
├────────────────────────────────┤
│ web-1.example.com   ● Berjalan │
│ 203.0.113.20 · fi-hel1 ·       │
│ 1xCPU-1GB                      │
│ USD 7,50/bln            ▸      │
├────────────────────────────────┤
│ db-1.example.com    ○ Berhenti │
│ …                              │
├────────────────────────────────┤
│ 1–2 dari 2      ◂      Berikut ▸│
└────────────────────────────────┘
```

### 6.2 Server — buat (`/servers/new`)

Satu halaman, 4 seksi bernomor, ringkasan biaya selalu terlihat.

**1440px**

```
┌──────────────┬───────────────────────────────────────────┬───────────────────────────┐
│ sidebar      │ Buat VPS                                  │ Ringkasan biaya           │
│              │ Zone, plan, sistem operasi, lalu konfirmasi│                           │
│              │                                           │ CPU 1 core      USD 2,40  │
│              │ 1 · Lokasi                                │ Memori 1 GB     USD 3,60  │
│              │ [Zone ▾ fi-hel1 — Helsinki          ]     │ Storage 25 GB   USD 1,50  │
│              │ · 3 zona publik tersedia                  │ ─────────────────────────  │
│              │                                           │ Total/bulan     USD 7,50  │
│              │ 2 · Ukuran server                         │                           │
│              │ [Family ▾ General purpose]                │ Estimasi dari /price      │
│              │ [Plan ▾ 1xCPU-1GB · 1 vCPU · 1024 MiB]    │ UpCloud, bukan tagihan    │
│              │ · 4 plan tersedia                         │ final.                    │
│              │                                           │ ┌───────────────────────┐ │
│              │ 3 · Sistem operasi & storage              │ │ DRY_RUN aktif: tidak  │ │
│              │ [OS ▾ Debian 12 (Bookworm)          ]     │ │ ada server nyata.     │ │
│              │ [Storage (GB) 25      ] · 10–250 GB       │ └───────────────────────┘ │
│              │                                           │                           │
│              │ 4 · Identitas & akses                     │                           │
│              │ [Hostname web-1.example.com            ]  │                           │
│              │ · hanya huruf kecil, angka, titik, strip  │                           │
│              │ [SSH public key (satu per baris)       ]  │                           │
│              │ [                                       ]  │                           │
│              │ ○ Pakai key default (1 tersedia)          │                           │
│              │ ○ Buat password sementara (sekali tampil) │                           │
│              │                                           │                           │
│              │ ▸ Buat VPS            ▸ Batal             │                           │
└──────────────┴───────────────────────────────────────────┴───────────────────────────┘
```

Aturan:

- Satu tombol primer saja ("Buat VPS"). "Batal" = kuiet.
- Ringkasan biaya **sticky**, tidak pernah terlipat. Saat form berubah, hanya
  panel ini yang di-refresh (HTMX `hx-post` ke `/servers/estimate`).
- Submit menampilkan dialog konfirmasi (C17) berisi hostname + total biaya +
  peringatan DRY_RUN, lalu masuk ke staged progress (C21).
- Error validasi di field masing-masing + ringkasan satu baris di atas tombol.

**768px**: panel biaya pindah ke bawah seksi 4 tapi tetap sebelum tombol,
dengan total di baris pertama. **360px**: satu kolom penuh, label di atas
kontrol, kontrol 44px, tombol primer lebar penuh.

### 6.3 Server — detail (`/servers/{uuid}`)

**1440px**

```
┌──────────────┬──────────────────────────────────────────────────────────────────────────┐
│ sidebar      │ ‹ Server   web-1.example.com        ● Berjalan     ▸ Hentikan  ▸ Mulai ulang│
│              │                                                                          │
│              │ ┌──────────────────────────────────────────┬───────────────────────────┐ │
│              │ │ Ringkasan │ Storage │ Log                │ Biaya                     │ │
│              │ │──────────────────────────────────────────│ CPU 1 core      USD 2,40  │ │
│              │ │ IP publik   203.0.113.20  ⧉              │ Memori          USD 3,60  │ │
│              │ │ IPv6        2a04:…  ⧉                    │ Storage 25 GB   USD 1,50  │ │
│              │ │ UUID        00a1b2c3…  ⧉                 │ Total/bulan     USD 7,50  │ │
│              │ │ Zone        fi-hel1 (Helsinki)           │                           │ │
│              │ │ Plan        1xCPU-1GB                    │ Dibuat 29 Nov 2026 17:22  │ │
│              │ │ OS          Debian 12 (Bookworm)         │ oleh telegram:111         │ │
│              │ │ Storage     25 GB maxiops                │                           │ │
│              │ │ Dibuat      29 Nov 2026, 17:22 WIB       │                           │ │
│              │ └──────────────────────────────────────────┴───────────────────────────┘ │
│              │                                                                          │
│              │ Akses                                                                    │
│              │ ssh root@203.0.113.20                            ⧉                       │
│              │ · Login memakai SSH key yang dikirim saat pembuatan.                     │
│              │                                                                          │
│              │ Zona berbahaya                                                           │
│              │ Menghapus VPS ikut menghapus storage-nya dan tidak bisa dibatalkan.      │
│              │ ▸ Hapus VPS                                                              │
└──────────────┴──────────────────────────────────────────────────────────────────────────┘
```

- Aksi daya mengubah badge status secara optimistis ke "Menghentikan…" lalu
  mengganti dengan hasil asli; bila gagal, banner error + status kembali.
- Tombol daya nonaktif bila status tidak memungkinkan (`start` saat `started`),
  dengan alasan di `title`.
- "Hapus VPS" dipisah garis 1px + jarak 48px, warna `danger`, butuh C17.
- **360px**: header aksi menumpuk; perintah ssh memakai `overflow-x: auto`;
  daftar `dl` satu kolom.

### 6.4 Preset (`/presets`)

```
┌──────────────┬──────────────────────────────────────────────────────────────────────────┐
│ sidebar      │ Preset                                      ▸ Buat preset                │
│              │ Template pembuatan cepat. Konfirmasi tetap diminta saat dipakai.          │
│              │ ┌──────────────────────────────────────────────────────────────────────┐ │
│              │ │ NAMA          ZONE    PLAN         OS            STORAGE   AKSI       │ │
│              │ ├──────────────────────────────────────────────────────────────────────┤ │
│              │ │ Server kecil  fi-hel1 1xCPU-1GB    Debian 12     25 GB     ▸ ▸ ▸     │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │ (▸ = Pakai · Ubah · Hapus)                                               │
└──────────────┴──────────────────────────────────────────────────────────────────────────┘
```

Form buat/ubah preset memakai layout dua kolom form + ringkasan seperti 6.2
tanpa progress (tidak ada pembuatan server). Hapus preset memakai C17 tanpa
ketik nama (bukan tindakan destruktif di UpCloud), tetap menyebut nama preset.

### 6.5 Log (`/logs`)

```
┌──────────────┬──────────────────────────────────────────────────────────────────────────┐
│ sidebar      │ Log aktivitas                                                            │
│              │ Hanya tambah; tidak ada yang bisa diubah atau dihapus di sini.            │
│              │ [⌕ Cari target  ]  [Aksi ▾]  [Status ▾]  [Aktor ▾]  [Periode ▾]  Reset    │
│              │ ┌──────────────────────────────────────────────────────────────────────┐ │
│              │ │ WAKTU            AKTOR      AKSI           TARGET        HASIL        │ │
│              │ ├──────────────────────────────────────────────────────────────────────┤ │
│              │ │ 29 Nov 17:22 WIB telegram:111 Buat VPS     web-1·00a1b2  ● Berhasil  │ │
│              │ │ 29 Nov 17:20 WIB web:admin   Hentikan VPS  db-1 ·00a1b3  ○ Gagal     │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │  1–2 dari 2                                        20 per halaman ▾      │
└──────────────┴──────────────────────────────────────────────────────────────────────────┘
```

Baris yang gagal bisa dibuka (disclosure) untuk melihat pesan lengkap; tidak
mengubah data. Filter hari memakai preset periode, bukan date picker ganda.

### 6.6 Pengaturan (`/settings`)

```
┌──────────────┬──────────────────────────────────────────────────────────────────────────┐
│ sidebar      │ Pengaturan                                                               │
│              │ ┌─ Akun UpCloud ───────────────────────────────────────────────────────┐ │
│              │ │ Username   contoh-user        Saldo  USD 42,50                       │ │
│              │ │ Batas      64 vCPU / 512 GB / 40960 GB storage                       │ │
│              │ │ Token      tersimpan di .env (tidak pernah ditampilkan)              │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │ ┌─ Batas lokal ────────────────────────────────────────────────────────┐ │
│              │ │ MAX_SERVERS 5 · MIN_CREDITS_REQUIRED USD 5,00 · MAX_MONTHLY_COST —   │ │
│              │ │ Mode DRY_RUN aktif                                                   │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │ ┌─ Preferensi form ────────────────────────────────────────────────────┐ │
│              │ │ [Zone ▾ fi-hel1] [Plan ▾ 1xCPU-1GB] [OS ▾ Debian 12] [Storage 25]   │ │
│              │ │ ▸ Simpan                                                             │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
│              │ ┌─ Cache data referensi ───────────────────────────────────────────────┐ │
│              │ │ zone 12 mnt · plan 12 mnt · template 12 mnt · harga 12 mnt           │ │
│              │ │ ▸ Muat ulang dari UpCloud                                            │ │
│              │ └──────────────────────────────────────────────────────────────────────┘ │
└──────────────┴──────────────────────────────────────────────────────────────────────────┘
```

Tidak ada field untuk token, password, atau API key — nilainya hanya dari `.env`,
ditampilkan sebagai status ("terisi"/"kosong") tanpa nilai.

### 6.7 Login (`/login`)

```
                    ┌────────────────────────────────────┐
                    │ autocrate-upcloud                  │
                    │ Masuk ke dashboard                 │
                    │ [Username                        ] │
                    │ [Password                        ] │
                    │ ▸ Masuk                            │
                    │ · Sesi berakhir otomatis 12 jam.   │
                    └────────────────────────────────────┘
                     kolom 360px, di tengah, tanpa ilustrasi
```

Gagal login: banner `danger` di atas tombol ("Username atau password salah.")
tanpa membedakan mana yang salah; setelah 5 percobaan, tombol `disabled` +
hitungan detik.

### 6.8 Error & status halaman kosong

```
┌──────────────────────────────────────┐     ┌──────────────────────────────────────┐
│ Token UpCloud ditolak (401).         │     │ Belum ada VPS.                       │
│ Periksa UPCLOUD_API_TOKEN di .env,   │     │ Buat yang pertama untuk mulai.       │
│ lalu jalankan ulang aplikasi.        │     │ ▸ Buat VPS                           │
│ ▸ Coba lagi        ▸ Buka Pengaturan │     └──────────────────────────────────────┘
└──────────────────────────────────────┘     (kosong karena filter: "Tidak ada VPS
(banner error C15, bukan halaman kosong)      cocok filter ini." + Reset filter)
```

---

## 7. Aturan interaksi & aksesibilitas

1. **Keyboard**: urutan fokus mengikuti urutan baca; `Tab` tidak pernah masuk ke
   sel tabel non-interaktif; fokus terlihat dengan `--focus-ring` (2px offset).
   `Esc` menutup dialog/dropdown. `Enter` mengirim form, `Ctrl/Cmd+Enter` tidak
   dipakai (hindari pembuatan tak sengaja).
2. **Target sentuh**: minimal 44×44px di ≤1023px, termasuk tombol salin.
3. **Tabel**: `<table>` semantik dengan `<th scope="col">`; kolom sortable
   `<th aria-sort="ascending|descending|none">` berisi tombol yang mengubah URL.
4. **Form**: setiap input punya `<label for>`; error dihubungkan
   `aria-describedby` + `aria-invalid="true"`; ringkasan error memakai
   `role="alert"`.
5. **Status**: badge memakai teks di dalam DOM (bukan `::after`), dan satu baris
   `aria-label` lengkap di tabel mobile.
6. **Aksi destruktif**: tidak pernah satu klik; dialog menyebut nama target;
   fokus awal di tombol batal; setelah selesai fokus kembali ke pemicu.
7. **Anti klik ganda**: tombol submit `disabled` + teks progres segera setelah
   submit; server menolak idempotency key yang sama (sudah ada di service layer).
8. **Waktu nyata**: staged progress memakai polling HTMX 1 detik ke endpoint
   status; berhenti saat selesai/gagal; setelah 5 menit menampilkan tautan ke
   log dan tombol muat ulang (bukan spinner abadi).
9. **Tanpa JavaScript**: form tetap berfungsi (POST biasa); HTMX hanya
   mempercepat, bukan satu-satunya jalan.
10. **Zoom 200%**: tidak ada teks terpotong; tabel berubah ke mode mobile pada
    ≤768px CSS, bukan hanya lebar perangkat.

---

## 8. Format tampilan (satu sumber: `app/core/formatting.py`)

| Jenis | Bentuk | Contoh |
|---|---|---|
| Mata uang | kode + spasi + 2 desimal, koma desimal | `USD 7,50` |
| Biaya per bulan | `USD 7,50/bln` (tabel), `USD 7,50` (panel rincian) | |
| Tanggal-waktu | `29 Nov 2026, 17:22 WIB` | |
| Tanggal saja | `29 Nov 2026` | |
| Ukuran penyimpanan | `25 GB` (tanpa desimal bila bulat) | |
| Memori | `1024 MiB` bila <1 GiB, `1 GB` bila bulat | |
| Durasi | `12s`, `1 mnt 40s` | |
| UUID | 8 karakter pertama + `⧉` menyalin penuh | `00a1b2c3` |
| Status | label Indonesia dari peta tetap | `Berjalan` |

Angka nol tidak disembunyikan: `USD 0,00` tetap ditampilkan. Nilai yang tidak
tersedia ditulis `—` dengan penjelasan, tidak pernah `0` palsu.

---

## 9. Matriks state yang harus ada di Tahap 5

| Halaman | loading | kosong | error | sukses | DRY_RUN |
|---|---|---|---|---|---|
| Server | skeleton tabel + lambat | belum ada VPS / tidak cocok filter | banner 401/402/503 + coba lagi | banner "VPS dibuat" | badge sidebar + banner |
| Buat VPS | menghitung biaya | — | error field + ringkasan | staged progress → link detail | banner di ringkasan + dialog |
| Detail | skeleton dl | — | gagal aksi daya → status balik | status baru + toast | banner |
| Preset | skeleton baris | belum ada preset | zone/plan kedaluwarsa ditandai | "Preset disimpan" | — |
| Log | skeleton baris | belum ada aktivitas | gagal muat + coba lagi | — | kolom DRY_RUN |
| Pengaturan | umur cache "…" | — | token kosong → instruksi | "Preferensi disimpan" | banner |
| Login | tombol "Memeriksa…" | — | galat generik + rate limit | redirect ke Server | — |

---

## 10. Serah terima ke Tahap 5

Tahap 5 wajib:

1. menerjemahkan §2–§4 menjadi `app/web/static/css/tokens.css` (custom
   properties, dua blok `:root` dan `[data-theme="dark"]`), lalu
   `app/web/static/css/app.css` untuk komponen C01–C29;
2. memakai **Tailwind hanya sebagai utilitas layout** bila perlu; warna, radius,
   bayangan, dan font selalu dari token (dilarang `slate-*`, `rounded-lg`,
   `shadow-md`);
3. menyertakan IBM Plex Sans/Mono self-hosted (`woff2` di `static/fonts/`);
4. memeriksa tiap halaman pada **360/768/1440px**, light & dark, keyboard saja,
   dan seluruh state di §9 sebelum menyerahkan.
