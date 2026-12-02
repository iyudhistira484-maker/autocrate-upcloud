"""Pemeriksaan UI statis: breakpoint, mode gelap, aksesibilitas keyboard.

Browser sungguhan tidak tersedia di lingkungan ini, jadi tata letak tidak bisa
dilihat langsung. Yang diuji di sini adalah kontrak CSS/DOM yang menjaga
breakpoint 360/768/1440 px, mode gelap, dan navigasi keyboard tetap benar.
"""

from __future__ import annotations

import re


def _css(client) -> str:
    return client.get("/static/css/app.css").text


def _tokens(client) -> str:
    return client.get("/static/css/tokens.css").text


def test_tokens_ringkas_dan_konsisten(client) -> None:
    tokens = _tokens(client)
    assert len(re.findall(r"--text-(?:lg|md|base|sm):", tokens)) == 4  # maksimal 4 ukuran
    assert "--font-sans: \"IBM Plex Sans\"" in tokens
    assert "--font-mono: \"IBM Plex Mono\"" in tokens
    # Spasi mengikuti skala 4px (nilai rem dikonversi ke piksel).
    for name, value in re.findall(r"(--space-\d+):\s*([\d.]+)rem", tokens):
        px = float(value) * 16
        assert px % 4 == 0, f"{name} = {px}px, bukan kelipatan 4px"


def test_radius_berlapis_dan_bayangan_terbatas(client) -> None:
    """Doktrin PiuVps: radius berlapis, bayangan hanya untuk lapisan.

    Sebelumnya token hanya boleh `radius-sm/md` <= 8px tanpa bayangan kartu.
    Desain PiuVps sengaja memberi kedalaman (panel, sidebar, dialog), jadi
    batasnya digeser — tetapi tetap dijaga agar tidak jadi "semua kotak".
    """
    tokens = _tokens(client)
    radii = {
        name: int(value)
        for name, value in re.findall(r"(--radius-[\w-]+):\s*(\d+)px", tokens)
    }
    assert radii["--radius-sm"] <= 8
    assert radii["--radius-md"] <= 12
    assert radii["--radius-lg"] <= 16
    assert radii["--radius-xl"] <= 24
    assert radii["--radius-pill"] == 999

    css = _css(client)
    # Bulat penuh hanya untuk badge status dan nomor langkah, bukan tombol.
    # Ambil nama kelas dari selektor (bukan dari nilai seperti `-0.005em`).
    # Hanya selektor terakhir sebelum `{` yang menentukan pemakai token; token
    # boleh dipakai pada kelas maupun turunannya (`.badge`, `.form-section > legend .optional`).
    # Pemakai = kelas terakhir pada selektor terakhir sebelum `{`; hanya itu
    # yang benar-benar diberi bentuk pil.
    selektor_pill = re.findall(r"([^{}]+)\{[^}]*var\(--radius-pill\)", css)
    pill_users = set()
    for blok in selektor_pill:
        terakhir = blok.split(",")[-1]
        kelas = re.findall(r"\.([a-zA-Z][\w-]*)", terakhir)
        if kelas:
            pill_users.add(kelas[-1])
    assert pill_users <= {"badge", "start-steps", "optional"}, pill_users

    # Bayangan hanya tiga tingkat + overlay dialog; tidak ada nama bebas.
    shadow_tokens = set(re.findall(r"(--shadow[\w-]*):", tokens))
    assert shadow_tokens == {"--shadow-overlay", "--shadow-1", "--shadow-2", "--shadow-3"}

    # Gradien merek dibatasi: satu token, dipakai sedikit tempat.
    grad_pemakai = len(re.findall(r"var\(--brand-grad\)", css))
    assert grad_pemakai <= 6, f"gradien merek dipakai {grad_pemakai} tempat, terlalu banyak"
    assert as_css_rules(client)


def test_dark_mode_mengganti_seluruh_warna_dasar(client) -> None:
    tokens = _tokens(client)
    light_block = tokens[tokens.find(":root") : tokens.find('[data-theme="dark"]')]
    dark_block = tokens[tokens.find('[data-theme="dark"]') :]
    dark_block = dark_block[: dark_block.find("@media")]
    for name in ("--bg", "--surface", "--border", "--text", "--text-muted"):
        assert name in light_block, f"{name} tidak ada di tema terang"
        assert name in dark_block, f"{name} tidak ada di tema gelap"
        assert _light_values(light_block, name) != _light_values(dark_block, name), name
    assert "--accent-solid" in dark_block  # aksen solid tetap sama agar kontras terjaga
    dark_colors = re.findall(r"--[\w-]+:\s*(#[0-9a-f]{6})", dark_block)
    assert len(dark_colors) >= 15


def _light_values(light_block: str, name: str) -> set[str]:
    return {
        value.lower()
        for token, value in re.findall(r"(--[\w-]+):\s*(#[0-9a-f]{6})", light_block)
        if token == name
    }


def test_breakpoint_mobile_360(client) -> None:
    css = _css(client)
    assert "max-width: 767px" in css
    # Satu berkas boleh punya beberapa blok 767px (komponen berbeda); semua
    # digabung sebelum diperiksa.
    awal = [m.start() for m in re.finditer(r"@media \(max-width: 767px\)", css)]
    assert awal, "tidak ada breakpoint 767px"
    potongan = []
    for i, pos in enumerate(awal):
        akhir = awal[i + 1] if i + 1 < len(awal) else len(css)
        potongan.append(css[pos:akhir])
    mobile = "\n".join(potongan)
    # Di layar 360 px kontrol naik ke 44 px dan tabel jadi daftar ringkas.
    assert "--control-height" in _tokens(client)
    assert "grid-template-columns" in mobile


def test_breakpoint_tablet_768_dan_desktop_1440(client) -> None:
    css = _css(client)
    assert "max-width: 899px" in css or "max-width: 1023px" in css
    assert "min-width: 1024px" in css
    assert "--content-max" in _tokens(client)


def test_kontrol_44px_di_mobile(client) -> None:
    tokens = _tokens(client)
    assert "--control-height: 36px" in tokens
    assert "--control-height-mobile: 44px" in tokens
    assert "@media (max-width: 1023px)" in tokens


def test_target_sentuh_tombol_ikon_mengikuti_token(client) -> None:
    css = _css(client)
    block = css[css.find(".btn-icon {") : css.find(".btn-icon {") + 220]
    assert "width: var(--control-height)" in block


def test_fokus_terlihat_di_semua_halaman(client) -> None:
    css = _css(client)
    assert ":focus-visible" in css
    # outline dihapus hanya karena diganti box-shadow cincin fokus 2 lapis.
    assert "box-shadow: var(--focus-ring)" in css
    assert "--focus-ring: 0 0 0 2px var(--bg), 0 0 0 4px var(--accent)" in _tokens(client)


def test_setiap_halaman_punya_skip_link_dan_heading_utama(client) -> None:
    for path in ("/", "/servers/new", "/presets", "/logs", "/settings"):
        body = client.get(path).text
        assert "Lewati ke konten" in body, path
        assert body.count("<h1") == 1, f"{path} harus punya tepat satu h1"


def test_input_selalu_punya_label(client, web_app) -> None:
    from fastapi.testclient import TestClient

    pages = [(client, path) for path in ("/servers/new", "/presets/new", "/settings")]
    # /login harus dibuka tanpa sesi, jadi pakai client baru.
    guest = TestClient(web_app, base_url="http://testserver", follow_redirects=False)
    pages.append((guest, "/login"))
    for visitor, path in pages:
        body = visitor.get(path).text
        assert body, f"halaman {path} kosong"
        for tag in re.findall(r"<input[^>]*>", body):
            if 'type="hidden"' in tag or 'type="radio"' in tag or 'type="checkbox"' in tag:
                continue  # radio/checkbox dibungkus <label class="choice">
            assert "id=" in tag, f"input tanpa id di {path}: {tag}"
        assert "<label" in body


def test_tombol_destruktif_terpisah_dan_berkonfirmasi(client) -> None:
    body = client.get("/servers/00a1b2c3-d4e5-4f60-8a7b-0123456789ab").text
    assert 'class="danger-zone"' in body
    assert "<dialog" in body and "Hapus permanen" in body
    assert 'name="csrf_token"' in body


def test_status_selalu_berupa_teks_bukan_warna_saja(client) -> None:
    body = client.get("/").text
    badges = re.findall(r'data-status="([\w-]+)"><span class="dot" aria-hidden="true"></span>([^<]+)</span>', body)
    assert badges, "badge status tidak ditemukan"
    labels = {label.strip() for _, label in badges}
    assert labels <= {"Berjalan", "Berhenti", "Memulai", "Menghentikan", "Memulai ulang", "Dalam proses", "Error", "Dihapus"}
    assert "Berjalan" in labels


def test_loading_state_ada_untuk_aksi_panjang(client) -> None:
    js = client.get("/static/js/app.js").text
    assert "aria-busy" in js
    assert "Memproses…" in js
    assert "data-no-lock" in js  # form tertentu boleh dikecualikan (mis. pencarian)


def test_dukungan_prefers_reduced_motion(client) -> None:
    assert "prefers-reduced-motion: reduce" in _css(client)
    assert "--duration-fast: 0ms" in _tokens(client)


def test_pencarian_dan_sortir_tabel_vps(client) -> None:
    body = client.get("/").text
    assert 'name="q"' in body
    assert 'name="sort"' in body
    assert "aria-sort" in body


def test_paginasi_dan_filter_log_bisa_dipakai_tanpa_mouse(client) -> None:
    body = client.get("/logs").text
    assert 'aria-label="Breadcrumb"' in body
    assert "Reset filter" in body or 'name="status"' in body


def test_mode_gelap_tidak_memakai_hex_di_komponen(client) -> None:
    css = _css(client)
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", css.replace("url(#", "")), "komponen warna harus lewat token"


def as_css_rules(client) -> bool:
    css = _css(client)
    assert css.count("{") == css.count("}")
    return True


def test_kontras_aksen_terhadap_teks_putih(client) -> None:
    """--accent-solid dipakai sebagai latar tombol utama dengan teks putih."""
    tokens = _tokens(client)

    def luminance(hex_color: str) -> float:
        raw = hex_color.lstrip("#")
        channels = [int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    for name in ("--accent-solid", "--accent-solid-hover", "--danger-solid"):
        value = re.search(rf"{name}:\s*(#[0-9a-f]{{6}})", tokens).group(1)
        light, dark = 1.0, luminance(value)
        ratio = (max(light, dark) + 0.05) / (min(light, dark) + 0.05)
        assert ratio >= 4.5, f"{name} {value} hanya {ratio:.2f}:1 terhadap teks putih"


def test_teks_utama_terhadap_latar_memenuhi_aa(client) -> None:
    tokens = _tokens(client)
    pairs = [("--text", "--bg"), ("--text", "--surface")]

    def luminance(hex_color: str) -> float:
        raw = hex_color.lstrip("#")
        channels = [int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    for theme_block in (tokens[: tokens.find('[data-theme="dark"]')], tokens[tokens.find('[data-theme="dark"]') :]):
        for fg_name, bg_name in pairs:
            fg = re.search(rf"{fg_name}:\s*(#[0-9a-f]{{6}})", theme_block).group(1)
            bg = re.search(rf"{bg_name}:\s*(#[0-9a-f]{{6}})", theme_block).group(1)
            bright, dim = max(luminance(fg), luminance(bg)), min(luminance(fg), luminance(bg))
            ratio = (bright + 0.05) / (dim + 0.05)
            assert ratio >= 7.0, f"{fg_name} di atas {bg_name} hanya {ratio:.2f}:1"


def test_tidak_ada_inline_style_yang_diblokir_csp(client) -> None:
    """CSP `style-src 'self'` tanpa 'unsafe-inline' memblokir atribut style.

    Semua gaya harus lewat kelas di app.css agar tampilan benar di browser
    sungguhan (bukan hanya di test yang tidak menegakkan CSP).
    """
    pages = ["/", "/servers/new", "/presets", "/presets/new", "/logs", "/settings"]
    ditemukan = []
    for path in pages:
        body = client.get(path).text
        for match in re.findall(r'<[^>]+\sstyle="[^"]*"[^>]*>', body):
            ditemukan.append((path, match[:80]))
    assert not ditemukan, f"inline style akan diblokir CSP: {ditemukan[:3]}"


def test_csp_tidak_mengizinkan_inline_style(client) -> None:
    headers = client.get("/").headers
    csp = headers.get("content-security-policy", "")
    assert "style-src 'self'" in csp
    assert "unsafe-inline" not in csp


def test_progress_bar_memakai_kelas_dan_batas_0_100(client) -> None:
    css = _css(client)
    assert ".progress-w-0 { width: 0%; }" in css
    assert ".progress-w-100 { width: 100%; }" in css
    # 101 kelas (0–100) + 1 kemunculan di komentar penjelas.
    assert len(re.findall(r"\.progress-w-\d+ \{ width:", css)) == 101


def test_tidak_ada_skrip_inline(client) -> None:
    """CSP `script-src 'self'` memblokir <script> tanpa src.

    Sebelumnya skrip settema ditulis inline, sehingga mode gelap tidak pernah
    aktif di browser sungguhan (test berbasis HTML tidak menegakkan CSP).
    """
    from fastapi.testclient import TestClient

    guest = TestClient(client.app, base_url="http://testserver", follow_redirects=False)
    halaman = [(client, path) for path in ("/", "/servers/new", "/presets", "/logs", "/settings")]
    halaman.append((guest, "/login"))
    for visitor, path in halaman:
        body = visitor.get(path).text
        inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", body)
        assert not inline, f"skrip inline di {path} akan diblokir CSP: {inline[:2]}"
        # URL boleh memuat cache buster `?v=<versi>` (sejak 1.2.0).
        assert re.search(r'<script src="/static/js/theme-init\.js(\?v=[^"]*)?"', body), path


def test_theme_init_tersedia_di_static(client) -> None:
    response = client.get("/static/js/theme-init.js")
    assert response.status_code == 200
    assert "data-theme" in response.text
    # Harus jalan sebelum CSS dimuat agar tidak berkedip.
    body = client.get("/").text
    assert body.index("theme-init.js") < body.index("css/tokens.css")
