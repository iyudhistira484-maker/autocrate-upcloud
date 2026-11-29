# CSS dashboard

Ditulis tangan, tanpa Tailwind build step. Urutan muat: `tokens.css` lalu `app.css`.

| Berkas | Isi |
|---|---|
| `tokens.css` | satu-satunya sumber warna, tipografi, spasi 4px, radius, fokus, gerak (`:root` terang + `[data-theme="dark"]`). Kontras tiap pasangan dihitung di `docs/DESIGN.md` dan dijaga `tests/web/test_ui_states.py`. |
| `app.css` | komponen C01–C29 dari `docs/DESIGN.md`, termasuk breakpoint `max-width:767px`, `min-width:1024px`, status badge, tabel VPS, dan zona hapus. |

Aturan: komponen tidak boleh memakai nilai hex langsung, hanya variabel token.
Satu-satunya gradient yang diizinkan adalah sapuan skeleton loading berwarna
netral; tidak ada glassmorphism, glow, atau bayangan kartu.
