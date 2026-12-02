"""Kelas CSS yang dipakai template harus benar-benar punya aturan.

Regresi nyata: formulir "Tambah akun" memakai `.field-hint`, `.field-error`,
dan `.check` yang **tidak punya satu pun aturan CSS**, dan input tidak memakai
kelas `.input`. Akibatnya semua teks tampil berukuran sama — label, petunjuk,
dan isi kolom — sehingga formulir terlihat seperti dokumen polos, bukan panel.

Tes ini memeriksa pasangan template ↔ CSS, jadi kelas yang lupa ditata akan
gagal di sini, bukan di mata pengguna.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "app/web/templates/pages/accounts.html"
CSS = ROOT / "app/web/static/css/app.css"


def _aturan(css: str) -> set[str]:
    """Nama kelas yang muncul sebagai selektor (bukan di dalam teks)."""
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", css))


def test_kelas_form_akun_punya_aturan_css() -> None:
    css = CSS.read_text(encoding="utf-8")
    dipakai = set(re.findall(r'class="([^"]+)"', TEMPLATE.read_text(encoding="utf-8")))
    kelas = {k for baris in dipakai for k in baris.split()}

    wajib = {"field-hint", "field-error", "check", "account-form", "form-section", "input"}
    hilang = wajib - _aturan(css)
    assert not hilang, f"kelas tanpa aturan CSS: {sorted(hilang)}"
    assert wajib <= kelas, "template berhenti memakai kelas yang diuji"


def test_input_form_akun_memakai_kelas_input() -> None:
    """Tanpa `.input`, tinggi, border, dan padding kolom tidak berlaku."""
    html = TEMPLATE.read_text(encoding="utf-8")
    for field in ("acc-label", "acc-slug", "acc-token", "acc-max-servers"):
        pola = rf'<input[^>]*id="{field}"[^>]*>'
        tag = re.search(pola, html)
        assert tag, f"input {field} tidak ditemukan"
        assert "input" in tag.group(0).split('class="')[1].split('"')[0].split(), (
            f'input {field} tidak memakai class="input"'
        )


def test_label_checkbox_tidak_diwarisi_gaya_tautan() -> None:
    """Label checkbox dulu tampil biru dan bergaris bawah seperti tautan."""
    css = CSS.read_text(encoding="utf-8")
    blok = re.search(r"\.check\s*\{([^}]*)\}", css)
    assert blok, "aturan .check hilang"
    assert "color: var(--text)" in blok.group(1).replace("\n  ", " ")


def test_formulir_di_atas_daftar_saat_belum_ada_akun() -> None:
    """Aksi utama harus terlihat lebih dulu, bukan setelah tabel kosong."""
    html = TEMPLATE.read_text(encoding="utf-8")
    tambah = html.index('id="tambah"')
    daftar = html.index("Akun terdaftar")
    assert tambah < daftar
