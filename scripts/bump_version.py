"""Naikkan versi aplikasi di satu tempat.

Versi hidup di `pyproject.toml` (dibaca `app/__init__.py`). Skrip ini mengubah
angka itu **dan** menambahkan bagian baru di `CHANGELOG.md`, karena rilis
ditolak workflow bila CHANGELOG tidak punya bagian untuk versi yang di-tag.

    python -m scripts.bump_version patch    # 1.0.0 -> 1.0.1
    python -m scripts.bump_version minor    # 1.0.0 -> 1.1.0
    python -m scripts.bump_version major    # 1.0.0 -> 2.0.0
    python -m scripts.bump_version 1.2.3    # angka eksplisit

Setelah itu (lihat docs/RILIS.md):

    git commit -am "rilis v1.1.0" && git push
    git tag v1.1.0 && git push origin v1.1.0
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
FALLBACK = ROOT / "app" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"

_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def baca_versi(pyproject: pathlib.Path = PYPROJECT) -> str:
    isi = pyproject.read_text(encoding="utf-8")
    cocok = re.search(r'^version\s*=\s*"([^"]+)"', isi, re.M)
    if not cocok:
        raise SystemExit("versi tidak ditemukan di pyproject.toml")
    return cocok.group(1)


def hitung(sekarang: str, perintah: str) -> str:
    """Hitung versi baru. `perintah` = patch|minor|major atau angka eksplisit."""
    if _SEMVER.match(perintah):
        return perintah
    mayor, minor, patch = (int(x) for x in sekarang.split("."))
    if perintah == "patch":
        return f"{mayor}.{minor}.{patch + 1}"
    if perintah == "minor":
        return f"{mayor}.{minor + 1}.0"
    if perintah == "major":
        return f"{mayor + 1}.0.0"
    raise SystemExit(f"perintah tidak dikenal: {perintah} (pakai patch|minor|major|X.Y.Z)")


def tulis_versi(baru: str, pyproject: pathlib.Path = PYPROJECT,
                fallback: pathlib.Path = FALLBACK) -> None:
    isi = pyproject.read_text(encoding="utf-8")
    isi = re.sub(r'^version\s*=\s*"[^"]+"', f'version = "{baru}"', isi, count=1, flags=re.M)
    pyproject.write_text(isi, encoding="utf-8")

    cadangan = fallback.read_text(encoding="utf-8")
    cadangan = re.sub(
        r'^FALLBACK_VERSION\s*=\s*"[^"]+"', f'FALLBACK_VERSION = "{baru}"',
        cadangan, count=1, flags=re.M,
    )
    fallback.write_text(cadangan, encoding="utf-8")


def tambah_changelog(baru: str, changelog: pathlib.Path = CHANGELOG,
                     hari: str | None = None) -> bool:
    """Sisipkan bagian versi baru di atas bagian versi terbaru.

    Mengembalikan False bila bagian itu sudah ada (idempoten).
    """
    isi = changelog.read_text(encoding="utf-8")
    if re.search(rf"^## \[{re.escape(baru)}\]", isi, re.M):
        return False

    tanggal = hari or dt.date.today().isoformat()
    bagian = (
        f"## [{baru}] — {tanggal}\n\n"
        "### Ditambahkan\n\n- \n\n"
        "### Diperbaiki\n\n- \n\n"
    )
    kepala = "## [1.0.0]"
    posisi = isi.find(kepala)
    if posisi < 0:
        raise SystemExit("bagian ## [1.0.0] tidak ditemukan di CHANGELOG.md")
    changelog.write_text(isi[:posisi] + bagian + isi[posisi:], encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Naikkan versi aplikasi")
    parser.add_argument("target", help="patch | minor | major | X.Y.Z")
    args = parser.parse_args(argv)

    sekarang = baca_versi()
    baru = hitung(sekarang, args.target)
    tulis_versi(baru)
    ditambah = tambah_changelog(baru)

    print(f"versi: {sekarang} -> {baru}")
    print(f"CHANGELOG: {'bagian baru dibuat' if ditambah else 'bagian sudah ada'}")
    print("Langkah berikutnya:")
    print(f"  1. isi bagian [{baru}] di CHANGELOG.md")
    print(f'  2. git commit -am "rilis v{baru}" && git push')
    print(f"  3. git tag v{baru} && git push origin v{baru}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
