"""Konfigurasi aplikasi.

Seluruh nilai dibaca dari environment / berkas .env (lihat .env.example).
Tidak ada nilai rahasia yang punya default yang berguna: token kosong berarti
aplikasi berjalan dalam mode dry-run dan akan menolak mode nyata.
"""

from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SSH_KEY_PREFIXES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com")


class Settings(BaseSettings):
    """Konfigurasi bertipe dengan validasi saat start."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Metrik Prometheus --------------------------------------------------
    # `/metrics` hanya didaftarkan bila diaktifkan DAN token terisi. Token wajib
    # karena metrik membocorkan pola pemakaian; jangan biarkan terbuka.
    metrics_enabled: bool = True
    metrics_path: str = "/metrics"
    metrics_token: SecretStr = SecretStr("")

    # --- Aplikasi -----------------------------------------------------------
    app_name: str = "autocrate-upcloud"
    app_env: str = "production"
    log_level: str = "INFO"
    tz: str = "Asia/Jakarta"

    # --- UpCloud ------------------------------------------------------------
    upcloud_api_token: SecretStr = SecretStr("")
    upcloud_api_base_url: str = "https://api.upcloud.com/1.3"
    upcloud_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    upcloud_max_retries: int = Field(default=3, ge=0, le=10)
    upcloud_backoff_base_seconds: float = Field(default=0.5, gt=0, le=10)
    upcloud_cache_ttl_seconds: int = Field(default=3600, ge=60, le=86_400)
    dry_run: bool = True
    # Multi-akun: token disimpan terenkripsi di DB dengan kunci ini.
    # Terpisah dari SESSION_SECRET supaya rotasi sesi tidak mematikan token akun.
    # Buat dengan: python -m app.core.cli gen-secret
    accounts_encryption_key: SecretStr = SecretStr("")
    # false = perilaku lama (satu akun dari UPCLOUD_API_TOKEN di .env).
    multi_account_enabled: bool = False

    # --- Batas biaya --------------------------------------------------------
    max_servers: int = Field(default=5, ge=0, le=500)
    min_credits_required: float = Field(default=5.0, ge=0)
    max_monthly_cost: float = Field(default=0.0, ge=0)
    server_state_timeout_seconds: int = Field(default=300, ge=30, le=3600)

    # --- Bot ----------------------------------------------------------------
    telegram_bot_token: SecretStr = SecretStr("")
    allowed_telegram_ids: str = ""
    telegram_use_webhook: bool = False
    telegram_webhook_path: str = "/tg/webhook"
    telegram_webhook_secret: SecretStr = SecretStr("")

    # --- Web ----------------------------------------------------------------
    admin_username: str = "admin"
    admin_password_hash: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("")
    session_cookie_name: str = "autocrate_session"
    session_max_age_seconds: int = Field(default=43_200, ge=300, le=604_800)
    # "auto" = secure hanya bila PUBLIC_BASE_URL https. Untuk akses **http**
    # (mis. IP:8000 atau uji lokal) nilai ini WAJIB false: browser membuang
    # cookie Secure di atas http, sehingga login gagal 403 "sesi kedaluwarsa".
    session_cookie_secure: str = "auto"
    # Tulis "http://IP:8000" bila sengaja memakai http. Ini juga mematikan
    # HSTS, supaya browser tidak dipaksa https ke host yang tidak punya TLS.
    allow_insecure_http: bool = False
    public_base_url: str = "http://localhost:8000"
    login_rate_limit_attempts: int = Field(default=5, ge=1, le=100)
    login_rate_limit_window_seconds: int = Field(default=300, ge=30, le=86_400)
    # Host header yang diizinkan. Wajib eksplisit di produksi agar Host header
    # injection tidak bisa membuat URL absolut palsu.
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    log_page_size: int = Field(default=20, ge=5, le=200)
    trusted_proxy_headers: bool = False

    # --- Database -----------------------------------------------------------
    database_url: str = "sqlite+pysqlite:////data/autocrate.db"
    sql_echo: bool = False

    # --- Default SSH --------------------------------------------------------
    default_ssh_public_key: str = ""

    # --- Tampilan -----------------------------------------------------------
    display_currency: str = "USD"
    display_timezone: str = "Asia/Jakarta"
    display_locale: str = "id-ID"

    # ------------------------------------------------------------------ utils
    @field_validator("upcloud_api_base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        value = value.rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("UPCLOUD_API_BASE_URL harus berupa URL http(s) yang valid")
        return value

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: str) -> str:
        value = value.rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("PUBLIC_BASE_URL harus berupa URL http(s) yang valid")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL harus salah satu: DEBUG, INFO, WARNING, ERROR, CRITICAL")
        return value

    @field_validator("session_cookie_secure")
    @classmethod
    def _validate_cookie_secure(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"auto", "true", "false"}:
            raise ValueError("SESSION_COOKIE_SECURE harus auto, true, atau false")
        return value

    @field_validator("default_ssh_public_key")
    @classmethod
    def _normalize_ssh_key(cls, value: str) -> str:
        # .env satu baris: izinkan penulisan \n sebagai pemisah baris.
        return value.replace("\\n", "\n").strip()

    @field_validator("telegram_webhook_path")
    @classmethod
    def _validate_webhook_path(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/"):
            value = "/" + value
        if not re.fullmatch(r"/[A-Za-z0-9_\-/]{3,120}", value):
            raise ValueError("TELEGRAM_WEBHOOK_PATH hanya boleh huruf, angka, - dan _")
        return value

    # ------------------------------------------------------------- turunan
    @property
    def upcloud_token(self) -> str:
        """Nilai token mentah. Hanya boleh dipakai UpCloudClient untuk header."""
        return self.upcloud_api_token.get_secret_value().strip()

    @property
    def has_upcloud_token(self) -> bool:
        return bool(self.upcloud_token)

    @property
    def allowed_telegram_id_set(self) -> frozenset[int]:
        ids: set[int] = set()
        for part in self.allowed_telegram_ids.replace(" ", "").split(","):
            if not part:
                continue
            if not part.lstrip("-").isdigit():
                raise ValueError(f"ALLOWED_TELEGRAM_IDS berisi nilai bukan angka: {part!r}")
            ids.add(int(part))
        return frozenset(ids)

    @property
    def default_ssh_keys(self) -> tuple[str, ...]:
        if not self.default_ssh_public_key:
            return ()
        return tuple(
            line.strip()
            for line in self.default_ssh_public_key.splitlines()
            if line.strip() and not line.strip().startswith("#")
        )

    @property
    def allowed_host_list(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def is_https(self) -> bool:
        return self.public_base_url.startswith("https://")

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure == "auto":
            return self.is_https
        return self.session_cookie_secure == "true"

    @property
    def hsts_enabled(self) -> bool:
        """HSTS hanya untuk https, dan tidak dipaksa bila pengguna memilih http."""
        return self.is_https and not self.allow_insecure_http

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def startup_problems(self) -> list[str]:
        """Masalah konfigurasi yang menghalangi start. Pesan tanpa nilai rahasia."""
        problems: list[str] = []
        if not self.dry_run and not self.has_upcloud_token:
            problems.append("DRY_RUN=false membutuhkan UPCLOUD_API_TOKEN yang terisi.")
        if self.has_upcloud_token and len(self.upcloud_token) < 20:
            problems.append("UPCLOUD_API_TOKEN tampak terlalu pendek. Periksa nilai di .env.")
        if len(self.session_secret.get_secret_value()) < 32:
            problems.append("SESSION_SECRET minimal 32 karakter. Buat dengan: python -c \"import secrets;print(secrets.token_urlsafe(48))\"")
        if not self.telegram_use_webhook and not self.telegram_bot_token.get_secret_value():
            problems.append("TELEGRAM_BOT_TOKEN kosong; bot tidak akan berjalan.")
        if self.telegram_use_webhook and not self.telegram_webhook_secret.get_secret_value():
            problems.append("TELEGRAM_WEBHOOK_SECRET wajib diisi bila TELEGRAM_USE_WEBHOOK=true.")
        # Kombinasi yang membuat dashboard tidak bisa dipakai sama sekali:
        # https dikonfigurasi (Secure/HSTS aktif) tetapi aksesnya http.
        if (
            self.session_cookie_secure == "auto"
            and self.is_https
            and self.allow_insecure_http
        ):
            problems.append(
                "PUBLIC_BASE_URL memakai https tetapi ALLOW_INSECURE_HTTP=true: "
                "cookie sesi akan dibuang browser dan login gagal. Hapus salah satunya."
            )

        if self.multi_account_enabled:
            accounts_key = self.accounts_encryption_key.get_secret_value().strip()
            if not accounts_key:
                problems.append(
                    "MULTI_ACCOUNT_ENABLED=true membutuhkan ACCOUNTS_ENCRYPTION_KEY "
                    "(buat dengan: python -m app.core.cli gen-secret)."
                )
            elif len(accounts_key) < 32:
                problems.append(
                    "ACCOUNTS_ENCRYPTION_KEY minimal 32 karakter "
                    "(buat dengan: python -m app.core.cli gen-secret)."
                )
            elif accounts_key == self.session_secret.get_secret_value().strip():
                problems.append(
                    "ACCOUNTS_ENCRYPTION_KEY harus BERBEDA dari SESSION_SECRET: "
                    "mengganti kunci sesi tidak boleh membuat token akun harus diisi ulang."
                )
        return problems

    def secrets_for_redaction(self) -> list[str]:
        """Nilai rahasia yang harus disensor dari log."""
        values = [
            self.upcloud_token,
            self.telegram_bot_token.get_secret_value(),
            self.telegram_webhook_secret.get_secret_value(),
            self.session_secret.get_secret_value(),
            self.admin_password_hash.get_secret_value(),
            self.accounts_encryption_key.get_secret_value(),
        ]
        return [v for v in values if v and len(v) >= 6]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
