"""Configuration from environment variables. Every variable is prefixed AUTOPRINT_V4_ so a
leftover V3 variable (SUPABASE_URL, DATABASE_URL, ...) can never be picked up by accident."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    storage_backend: str = "local"                 # "local" (dev/test) or "supabase" (the live site)
    local_storage_dir: str = ".localstorage"
    public_base_url: str = "http://127.0.0.1:8000"  # used to build signed upload URLs for local storage
    signing_key: str = field(default="", repr=False)
    supabase_url: str = ""
    supabase_secret_key: str = field(default="", repr=False)
    supabase_publishable_key: str = ""             # public by design; used for email sign-in (Supabase Auth)
    web_base_url: str = "https://autoprint-v4.vercel.app"   # where the sign-in email sends the shopkeeper back to
    storage_bucket: str = "print-documents"
    maintenance_token: str = field(default="", repr=False)
    background_maintenance: bool = True           # False on serverless hosts, where a scheduler calls /v1/internal/maintenance
    max_upload_bytes: int = 26_214_400              # 25 MiB
    upload_url_ttl_seconds: int = 900
    download_url_ttl_seconds: int = 300
    # The shop app checks in every 5 minutes when it is listening for wake signals (app/wake.py), every minute
    # otherwise, so a computer counts as online for 7 minutes after its last check-in. A PC that is switched off
    # therefore still shows as open for up to 7 minutes; its orders wait for it, they are not lost.
    agent_online_seconds: int = 420
    maintenance_interval_seconds: int = 60
    environment: str = "development"
    allowed_origins: tuple[str, ...] = ()
    # WhatsApp Cloud API intake (app/intake.py, docs/INTAKE_DESIGN.md). All three empty (the default): the WhatsApp
    # routes answer 404 and nothing else changes.
    whatsapp_app_secret: str = field(default="", repr=False)
    whatsapp_access_token: str = field(default="", repr=False)
    whatsapp_verify_token: str = field(default="", repr=False)
    # AutoPrint's one WhatsApp number (H-25), public: digits with country code, e.g. 919876543210. Shown to customers
    # (the shop poster's "Send on WhatsApp" link) only when it is valid and WhatsApp intake is fully configured.
    whatsapp_number: str = ""

    @property
    def whatsapp_enabled(self) -> bool:
        return bool(self.whatsapp_app_secret and self.whatsapp_access_token and self.whatsapp_verify_token)

    @property
    def public_whatsapp_number(self) -> "str | None":
        """The number customers may message, or None: unset, not 8 to 15 digits, or WhatsApp intake not configured."""
        n = self.whatsapp_number
        if self.whatsapp_enabled and n.isascii() and n.isdigit() and 8 <= len(n) <= 15:
            return n
        return None

    @property
    def limiter_secret(self) -> str:
        """The secret that salts the hash of a caller's address in the rate limiter, so the stored bucket names cannot
        be turned back into addresses. The signing key when there is one (development, tests); in production, where
        the signing key is not needed and is normally not set, the Supabase secret key, which production cannot start
        without; then the maintenance token. Never empty: validate() refuses to start otherwise."""
        return self.signing_key or self.supabase_secret_key or self.maintenance_token

    def validate(self) -> "Settings":
        if not self.database_url.startswith(("postgresql://", "postgres://")):
            raise ConfigError("AUTOPRINT_V4_DATABASE_URL must be a PostgreSQL URL")
        if self.storage_backend not in {"local", "supabase"}:
            raise ConfigError("AUTOPRINT_V4_STORAGE_BACKEND must be 'local' or 'supabase'")
        if self.storage_backend == "supabase" and not (self.supabase_url.startswith("https://") and self.supabase_secret_key):
            raise ConfigError("AUTOPRINT_V4_SUPABASE_URL (https) and AUTOPRINT_V4_SUPABASE_SECRET_KEY are required for supabase storage")
        if self.storage_backend == "local" and len(self.signing_key) < 32:
            raise ConfigError("AUTOPRINT_V4_SIGNING_KEY must be at least 32 characters for local storage")
        if not self.limiter_secret:
            raise ConfigError("no server secret to protect the rate limiter: set AUTOPRINT_V4_SIGNING_KEY, "
                              "AUTOPRINT_V4_SUPABASE_SECRET_KEY or AUTOPRINT_V4_MAINTENANCE_TOKEN")
        if self.environment == "production":
            if self.storage_backend == "local":
                raise ConfigError("local storage is for development and tests only")
            if "*" in self.allowed_origins or not self.allowed_origins:
                raise ConfigError("AUTOPRINT_V4_ALLOWED_ORIGINS must list explicit origins in production")
        return self


def _origins(raw: str) -> tuple[str, ...]:
    return tuple(o.strip() for o in raw.split(",") if o.strip())


def load_settings(env: dict | None = None) -> Settings:
    e = os.environ if env is None else env
    url = e.get("AUTOPRINT_V4_DATABASE_URL", "")
    if not url:
        raise ConfigError("AUTOPRINT_V4_DATABASE_URL is required")
    return Settings(
        database_url=url,
        storage_backend=e.get("AUTOPRINT_V4_STORAGE_BACKEND", "local"),
        local_storage_dir=e.get("AUTOPRINT_V4_LOCAL_STORAGE_DIR", ".localstorage"),
        public_base_url=e.get("AUTOPRINT_V4_PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
        signing_key=e.get("AUTOPRINT_V4_SIGNING_KEY", ""),
        supabase_url=e.get("AUTOPRINT_V4_SUPABASE_URL", ""),
        supabase_secret_key=e.get("AUTOPRINT_V4_SUPABASE_SECRET_KEY", ""),
        supabase_publishable_key=e.get("AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY", ""),
        web_base_url=e.get("AUTOPRINT_V4_WEB_BASE_URL", "https://autoprint-v4.vercel.app").rstrip("/"),
        storage_bucket=e.get("AUTOPRINT_V4_STORAGE_BUCKET", "print-documents"),
        maintenance_token=e.get("AUTOPRINT_V4_MAINTENANCE_TOKEN", ""),
        background_maintenance=e.get("AUTOPRINT_V4_BACKGROUND_MAINTENANCE", "true").strip().lower() in {"1", "true", "yes"},
        environment=e.get("AUTOPRINT_V4_ENVIRONMENT", "development"),
        allowed_origins=_origins(e.get("AUTOPRINT_V4_ALLOWED_ORIGINS", "")),
        whatsapp_app_secret=e.get("AUTOPRINT_V4_WHATSAPP_APP_SECRET", "").strip(),
        whatsapp_access_token=e.get("AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN", "").strip(),
        whatsapp_verify_token=e.get("AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN", "").strip(),
        whatsapp_number=e.get("AUTOPRINT_V4_WHATSAPP_NUMBER", "").strip(),
    ).validate()
