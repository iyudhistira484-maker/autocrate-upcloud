"""Penjaga versi: satu angka untuk pyproject, aplikasi, `/healthz`, dan CHANGELOG.

Tanpa tes ini, `pyproject.toml` dan `app.FALLBACK_VERSION` mudah berbeda dan
rilis akan memakai nomor yang salah.
"""

from __future__ import annotations

import pathlib
import re

import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _pyproject_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def test_versi_pyproject_sama_dengan_cadangan() -> None:
    from app import FALLBACK_VERSION

    assert _pyproject_version() == FALLBACK_VERSION


def test_versi_aplikasi_sama_dengan_pyproject() -> None:
    from app import __version__

    assert __version__() == _pyproject_version()


def test_versi_healthz_sama_dengan_pyproject() -> None:
    from app.web.app import APP_VERSION

    assert APP_VERSION == _pyproject_version()


def test_versi_semver_tanpa_awalan_v() -> None:
    version = _pyproject_version()
    assert re.fullmatch(r"\d+\.\d+\.\d+([.-][0-9A-Za-z.-]+)?", version), version
    assert not version.startswith("v")


def test_changelog_punya_bagian_untuk_versi_ini() -> None:
    """Rilis gagal bila CHANGELOG tidak punya bagian untuk versi sekarang."""
    teks = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    version = _pyproject_version()
    assert re.search(rf"^## \[{re.escape(version)}\]", teks, re.M), version


def test_cli_version_mencetak_angka_yang_sama(capsys) -> None:
    from app.core import cli

    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == _pyproject_version()
