"""Berkas deployment: compose, Dockerfile, unit systemd, dan contoh proxy.

Tidak ada Docker/systemd di lingkungan uji, jadi yang diperiksa adalah isi
berkas: service yang wajib ada, port yang tidak boleh terbuka ke publik,
env yang dibaca, dan direktif pengerasan.
"""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]


def test_compose_valid_dan_punya_dua_service() -> None:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert set(data["services"]) == {"web", "bot"}
    assert data["services"]["bot"]["profiles"] == ["bot"]
    assert data["volumes"]["autocrate-data"]["name"] == "autocrate-data"


def test_ada_jalur_override_tanpa_menyunting_berkas_terlacak() -> None:
    """`docker-compose.yml` dilacak git; suntingan lokal akan hilang saat pull.

    Jalur resmi untuk mengubah port adalah `docker-compose.override.yml`, yang
    diabaikan git. Berkas contohnya wajib ada agar pengguna punya titik mulai.
    """
    contoh = ROOT / "docker-compose.override.example.yml"
    assert contoh.exists(), "docker-compose.override.example.yml hilang"
    data = yaml.safe_load(contoh.read_text())
    assert data["services"]["web"]["ports"] == ["8000:8000"]

    diabaikan = (ROOT / ".gitignore").read_text()
    assert "docker-compose.override.yml" in diabaikan


def test_port_web_hanya_localhost() -> None:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert data["services"]["web"]["ports"] == ["127.0.0.1:8000:8000"]


def test_database_selalu_di_volume() -> None:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    for name in ("web", "bot"):
        service = data["services"][name]
        assert service["environment"]["DATABASE_URL"] == "sqlite+pysqlite:////data/autocrate.db"
        assert "autocrate-data:/data" in service["volumes"]


def test_pengerasan_compose() -> None:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    web = data["services"]["web"]
    assert web["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in web["security_opt"]
    assert web["restart"] == "unless-stopped"
    assert web["logging"]["options"]["max-size"] == "10m"
    assert web["healthcheck"]["test"][0] == "CMD"


def test_bot_menunggu_web_sehat() -> None:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert data["services"]["bot"]["depends_on"]["web"]["condition"] == "service_healthy"
    assert data["services"]["bot"]["command"] == ["python", "-m", "app.bot.main"]


def test_dockerfile_tanpa_root_dan_satu_worker() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "USER app" in dockerfile
    assert "--workers\", \"1\"" in dockerfile or "--workers 1" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/healthz" in dockerfile
    assert "python:3.12-slim" in dockerfile
    # Stage builder dipakai, jadi runtime tidak butuh compiler.
    assert dockerfile.count("FROM python:3.12-slim") == 2


def test_dockerignore_tidak_membocorkan_rahasia() -> None:
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".env" in ignored
    assert "*.db" in ignored
    assert "tests" in ignored
    assert not any(line.startswith("!.env") for line in ignored)


def test_unit_systemd_web() -> None:
    unit = (ROOT / "deploy/autocrate-web.service").read_text()
    assert "ExecStart=/opt/autocrate-upcloud/.venv/bin/uvicorn" in unit
    assert "--workers 1" in unit
    assert "EnvironmentFile=/etc/autocrate/autocrate.env" in unit
    assert "User=autocrate" in unit
    assert "ReadWritePaths=/var/lib/autocrate" in unit
    for directive in (
        "NoNewPrivileges=true",
        "ProtectSystem=strict",
        "PrivateTmp=true",
        "ProtectHome=true",
        "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX",
        "UMask=0077",
    ):
        assert directive in unit
    # Hanya mendengarkan localhost; proxy yang menghadap internet.
    assert "--host 127.0.0.1" in unit


def test_unit_systemd_bot_memakai_entrypoint_polling() -> None:
    unit = (ROOT / "deploy/autocrate-bot.service").read_text()
    assert "python -m app.bot.main" in unit
    assert "After=network-online.target autocrate-web.service" in unit


def test_contoh_proxy_mengirim_ip_asli() -> None:
    caddy = (ROOT / "deploy/Caddyfile.example").read_text()
    nginx = (ROOT / "deploy/nginx.conf.example").read_text()
    assert "reverse_proxy 127.0.0.1:8000" in caddy
    assert "X-Forwarded-For" in caddy and "X-Forwarded-For" in nginx
    assert "Strict-Transport-Security" in caddy and "Strict-Transport-Security" in nginx
    assert "proxy_pass http://autocrate_web" in nginx
    assert "max_size 1MB" in caddy and "client_max_body_size 1m" in nginx


def test_env_example_bisa_dibaca_settings() -> None:
    from app.core.config import Settings

    settings = Settings(_env_file=str(ROOT / ".env.example"))
    assert settings.dry_run is True
    assert settings.telegram_use_webhook is False
    assert settings.allowed_host_list
    assert settings.database_url.startswith("sqlite+pysqlite:////")
    # Tidak ada nilai rahasia yang benar-benar terisi di berkas contoh.
    assert settings.upcloud_token.startswith("ganti-dengan")
    assert settings.session_secret.get_secret_value() == "ganti-dengan-32-byte-acak"


@pytest.mark.parametrize(("path", "forbidden"), [
    ("deploy/nginx.conf.example", "$proxy_add_x_forwarded_for"),
    ("deploy/Caddyfile.example", "{remote_host}"),
])
def test_proxy_menimpa_x_forwarded_for(path: str, forbidden: str) -> None:
    """`proxy_add_x_forwarded_for` menambah header klien → rate limit bisa dilewati.

    Nginx harus memakai `$remote_addr` (menimpa). Caddy memakai `{remote_host}`
    yang juga menimpa; keduanya dijaga agar tidak ada yang "memperbaiki" berkas
    contoh kembali ke pola yang menambahkan header.
    """
    raw = (ROOT / path).read_text()
    # Komentar boleh menyebut pola yang salah; yang diperiksa baris aktif saja.
    text = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#"))
    assert "X-Forwarded-For" in text
    if path.endswith(".example") and path.startswith("deploy/nginx"):
        assert forbidden not in text
        assert "proxy_set_header X-Forwarded-For $remote_addr;" in text
    else:
        assert "header_up X-Forwarded-For {remote_host}" in text
