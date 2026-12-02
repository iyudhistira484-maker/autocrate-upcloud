"""Tautan antar-dokumen harus benar-benar ada.

Dokumentasi pemulihan hanya berguna kalau bisa **ditemukan** dan **tidak
menyesatkan** saat dibutuhkan. Tes ini menjalankan hal yang tidak bisa dilihat
mata manusia dengan cepat:

1. setiap tautan relatif `[...](berkas.md)` menunjuk berkas yang ada,
2. setiap tautan ber-anchor (`berkas.md#judul`) cocok dengan judul asli setelah
   dinormalisasi seperti GitHub (huruf kecil, spasi → `-`, tanda baca dibuang),
3. `TROUBLESHOOTING.md`, `PEMULIHAN.md`, dan `INSTALL-UBUNTU.md` saling
   merujuk — supaya orang yang panik tidak berhenti di dokumen yang salah.
"""

from __future__ import annotations

import pathlib
import re
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOKUMEN = sorted(ROOT.glob("*.md")) + sorted((ROOT / "docs").glob("*.md"))

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_JUDUL = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.M)


def _anchor(judul: str) -> str:
    """Normalisasi judul menjadi anchor gaya GitHub."""
    teks = judul.strip().lower()
    teks = re.sub(r"`|\*|~~", "", teks)              # penanda format
    teks = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", teks)  # tautan di dalam judul
    teks = unicodedata.normalize("NFKD", teks)
    teks = re.sub(r"[^\w\s-]", "", teks)             # buang tanda baca
    return re.sub(r"\s+", "-", teks.strip())


def _anchor_tersedia(berkas: pathlib.Path) -> set[str]:
    return {_anchor(j) for j in _JUDUL.findall(berkas.read_text(encoding="utf-8"))}


def _tautan_relatif(berkas: pathlib.Path):
    for target in _LINK.findall(berkas.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        yield target


def test_semua_tautan_md_menunjuk_berkas_yang_ada() -> None:
    hilang: list[str] = []
    for berkas in DOKUMEN:
        for target in _tautan_relatif(berkas):
            jalur = target.split("#", 1)[0]
            if not jalur:  # tautan antar-anchor dalam berkas yang sama
                continue
            if not (berkas.parent / jalur).exists():
                hilang.append(f"{berkas.relative_to(ROOT)} -> {target}")
    assert not hilang, "tautan mati:\n" + "\n".join(hilang)


def test_semua_anchor_cocok_dengan_judul() -> None:
    salah: list[str] = []
    for berkas in DOKUMEN:
        for target in _tautan_relatif(berkas):
            if "#" not in target:
                continue
            jalur, anchor = target.split("#", 1)
            tujuan = (berkas.parent / jalur) if jalur else berkas
            if not tujuan.exists():
                continue  # sudah dilaporkan tes sebelumnya
            if anchor not in _anchor_tersedia(tujuan):
                tersedia = sorted(_anchor_tersedia(tujuan))[:6]
                salah.append(f"{berkas.relative_to(ROOT)} -> {target} (tersedia: {tersedia})")
    assert not salah, "anchor tidak ditemukan:\n" + "\n".join(salah)


def test_tiga_dokumen_bantuan_saling_merujuk() -> None:
    """Tanpa ini, orang yang panik berhenti di dokumen yang salah."""
    triage = (ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
    pulih = (ROOT / "docs" / "PEMULIHAN.md").read_text(encoding="utf-8")
    pasang = (ROOT / "docs" / "INSTALL-UBUNTU.md").read_text(encoding="utf-8")

    assert "PEMULIHAN.md" in triage, "TROUBLESHOOTING harus menunjuk runbook pemulihan"
    assert "TROUBLESHOOTING.md" in pulih, "PEMULIHAN harus menunjuk TROUBLESHOOTING"
    assert "PEMULIHAN.md" in pasang, "INSTALL-UBUNTU harus menunjuk runbook pemulihan"

    deploy = (ROOT / "docs" / "DEPLOY-VPS.md").read_text(encoding="utf-8")
    assert "TROUBLESHOOTING.md" in deploy
    assert "PEMULIHAN.md" in deploy
    assert "DEPLOY-VPS.md" in pasang, "INSTALL-UBUNTU harus menunjuk panduan deploy"
    assert "INSTALL-UBUNTU.md" in deploy, "DEPLOY-VPS harus menunjuk panduan rinci"
    assert "TROUBLESHOOTING.md" in pasang, "INSTALL-UBUNTU harus menunjuk troubleshooting"


def test_pemulihan_wajib_menyebut_kunci_enkripsi() -> None:
    """Kesalahan paling berbahaya saat backup: lupa menyertakan kunci enkripsi."""
    isi = (ROOT / "docs" / "PEMULIHAN.md").read_text(encoding="utf-8")
    assert "ACCOUNTS_ENCRYPTION_KEY" in isi
    assert "di tempat terpisah" in isi
