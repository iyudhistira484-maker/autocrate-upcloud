# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# autocrate-upcloud — satu image untuk dashboard web dan bot Telegram.
# Multi-stage: dependensi dibangun di builder, runtime hanya berisi venv + app.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# requirements lebih dulu agar cache lapisan tidak batal saat kode berubah.
COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt


FROM python:3.12-slim AS runtime

# Versi image; diisi workflow rilis dari tag. Dipakai `/healthz` bila paket
# tidak terpasang sebagai distribusi (kasus normal di dalam image).
ARG APP_VERSION=1.4.0
ENV APP_VERSION=${APP_VERSION}
LABEL org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.title="autocrate-upcloud"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    TZ=Asia/Jakarta \
    APP_ENV=production

# tzdata: zona waktu untuk tampilan (WIB). curl: healthcheck compose.
# `apt-get upgrade` sengaja dipakai agar patch keamanan base image ikut masuk.
RUN apt-get update \
    && apt-get -y upgrade \
    && apt-get install -y --no-install-recommends tzdata curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Tanpa root. UID/GID tetap 10001 agar volume bisa diatur pemiliknya.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app app

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
# README & docs tidak masuk image (lihat .dockerignore); hanya kode aplikasi.
COPY --chown=app:app app ./app
# pyproject.toml dibawa karena versi aplikasi(/healthz) dibaca dari sana.
COPY --chown=app:app pyproject.toml ./
COPY --chown=app:app scripts/__init__.py scripts/smoke_web.py ./scripts/

# Volume data: SQLite + WAL. Dibuat di sini supaya bisa di-chown sebelum mount.
RUN mkdir -p /data && chown -R app:app /data
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

# Satu worker: WebFlowStore (progres job) hidup di memori proses.
# Header X-Forwarded-For TIDAK dipercaya di sini (uvicorn --proxy-headers mati):
# percayai hanya bila TRUSTED_PROXY_HEADERS=true dan ada reverse proxy sendiri.
CMD ["uvicorn", "app.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
