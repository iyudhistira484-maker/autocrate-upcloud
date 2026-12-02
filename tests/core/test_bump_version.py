"""Skrip naik versi: hitungan benar, dua berkas sinkron, CHANGELOG tidak ganda."""

from __future__ import annotations

import pathlib

import pytest

from scripts import bump_version


def test_hitung_patch_minor_major() -> None:
    assert bump_version.hitung("1.0.0", "patch") == "1.0.1"
    assert bump_version.hitung("1.2.9", "patch") == "1.2.10"
    assert bump_version.hitung("1.2.9", "minor") == "1.3.0"
    assert bump_version.hitung("1.9.9", "major") == "2.0.0"


def test_hitung_angka_eksplisit_dipakai_apa_adanya() -> None:
    assert bump_version.hitung("1.0.0", "3.4.5") == "3.4.5"


def test_perintah_ngawur_ditolak() -> None:
    with pytest.raises(SystemExit):
        bump_version.hitung("1.0.0", "terbaru")


def test_tulis_versi_menyinkronkan_pyproject_dan_cadangan(tmp_path: pathlib.Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    fallback = tmp_path / "__init__.py"
    pyproject.write_text('[project]\nname = "x"\nversion = "1.0.0"\n', encoding="utf-8")
    fallback.write_text('FALLBACK_VERSION = "1.0.0"\n', encoding="utf-8")

    bump_version.tulis_versi("1.1.0", pyproject, fallback)

    assert 'version = "1.1.0"' in pyproject.read_text(encoding="utf-8")
    assert 'FALLBACK_VERSION = "1.1.0"' in fallback.read_text(encoding="utf-8")
    # nama paket tidak ikut berubah
    assert 'name = "x"' in pyproject.read_text(encoding="utf-8")


def test_changelog_disispkan_di_atas_dan_idempoten(tmp_path: pathlib.Path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\npengantar\n\n## [1.0.0] — 2026-01-01\n\n- lama\n", encoding="utf-8"
    )

    assert bump_version.tambah_changelog("1.1.0", changelog, hari="2026-02-02") is True
    isi = changelog.read_text(encoding="utf-8")
    assert isi.index("## [1.1.0]") < isi.index("## [1.0.0]")
    assert "— 2026-02-02" in isi

    # dijalankan lagi tidak boleh menduplikasi
    assert bump_version.tambah_changelog("1.1.0", changelog) is False
    assert isi.count("## [1.1.0]") == 1


def test_versi_repo_saat_ini_konsisten() -> None:
    """Penjaga: pyproject dan cadangan tidak boleh berbeda."""
    from app import FALLBACK_VERSION

    assert bump_version.baca_versi() == FALLBACK_VERSION
