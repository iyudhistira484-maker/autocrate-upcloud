"""autocrate-upcloud: dashboard web + bot Telegram untuk UpCloud.

Versi aplikasi dibaca dari satu tempat (`pyproject.toml`) agar `/healthz`,
CLI, dan tag rilis tidak pernah berbeda angka. Bila paket tidak terpasang
(mis. dijalankan langsung dari checkout), `importlib.metadata` gagal dan
nilai cadangan dipakai — nilainya dijaga tes.
"""

from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError, version as _dist_version

# Cadangan bila dijalankan dari source tanpa instalasi paket. Harus sama dengan
# `version` di pyproject.toml (dijaga tests/core/test_version.py).
FALLBACK_VERSION = "1.2.4"


def __version__() -> str:
    # Di dalam image, paket tidak dipasang sebagai distribusi; Dockerfile
    # mengisi APP_VERSION dari tag rilis agar `/healthz` tetap melaporkan versi.
    env = os.environ.get("APP_VERSION", "").strip()
    if env:
        return env
    try:
        return _dist_version("autocrate-upcloud")
    except PackageNotFoundError:  # pragma: no cover - hanya saat belum terpasang
        return FALLBACK_VERSION
