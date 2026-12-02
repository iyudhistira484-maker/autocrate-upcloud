"""Daftar path rute efektif dari aplikasi FastAPI.

Starlette 1.x menyimpan `include_router()` sebagai `_IncludedRouter` (lazy):
`app.routes` tidak lagi berisi `APIRoute` langsung, sehingga
`{route.path for route in app.routes}` hanya melihat `/healthz`, `/readyz`,
dan `/static`. Helper ini memakai API introspeksi resmi FastAPI sehingga tes
bisa memeriksa path yang benar-benar terdaftar.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts


def route_paths(app: FastAPI) -> set[str]:
    paths: set[str] = set()
    for ctx in iter_route_contexts(app.router.routes):
        for atribut in ("path", "path_format"):
            nilai = getattr(ctx, atribut, None)
            if isinstance(nilai, str) and nilai:
                paths.add(nilai)
    return paths
