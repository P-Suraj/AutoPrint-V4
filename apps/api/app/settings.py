"""Configuration from environment variables. Every variable is prefixed AUTOPRINT_V4_ so a
leftover V3 variable (SUPABASE_URL, DATABASE_URL, ...) can never be picked up by accident."""
from __future__ import annotations

import hashlib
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
    finflow_backend: str = "off"                   # online payment: "off", "fake" (development, no real money) or "http"
    finflow_url: str = ""
    finflow_service_key: str = field(default="", repr=False)
    finflow_webhook_secret: str = field(default="", repr=False)
    finflow_environment: str = "sandbox"           # "sandbox" or "live"; a confirmation from the other one is never used
    # Razorpay (backend "razorpay", H-35/H-36): TEST keys only in this build. The names are the founder's (.env).
    razorpay_key_id: str = ""
    razorpay_key_secret: str = field(default="", repr=False)
    razorpay_webhook_secret: str = field(default="", repr=False)
    razorpay_fee_bps: int = 236                    # Razorpay's fee added to the customer's price (H-36)
    contact_key: str = field(default="", repr=False)   # encrypts prepaid customers' numbers (H-37)

    @property
    def contact_secret(self) -> str:
        """AUTOPRINT_V4_CONTACT_KEY, or one derived from the signing key. Never stored in the database."""
        if self.contact_key:
            return self.contact_key
        base = self.signing_key or self.supabase_secret_key or self.maintenance_token
        return hashlib.sha256(f"contact-key|{base}".encode()).hexdigest() if base else ""

    @property
    def finflow_secret(self) -> str:
        """The secret that signs the payment service's messages to us. The pretend service (backend "fake") may run
        without one being set: it is then derived from the signing key, so nothing outside this process can know it."""
        if self.finflow_webhook_secret or self.finflow_backend != "fake" or not self.signing_key:
            return self.finflow_webhook_secret
        return hashlib.sha256(f"finflow-webhook|{self.signing_key}".encode()).hexdigest()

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
        if self.finflow_backend not in {"off", "fake", "http", "razorpay"}:
            raise ConfigError("AUTOPRINT_V4_FINFLOW_BACKEND must be 'off', 'fake', 'http' or 'razorpay'")
        if self.finflow_backend == "razorpay":
            if not self.razorpay_key_id.startswith("rzp_test_"):
                raise ConfigError("RAZORPAY_KEY_ID must be a TEST key (rzp_test_...): live keys are refused in this build")
            if not self.razorpay_key_secret:
                raise ConfigError("RAZORPAY_KEY_SECRET is required for the razorpay backend")
            if not 0 <= self.razorpay_fee_bps < 1000:
                raise ConfigError("AUTOPRINT_V4_RAZORPAY_FEE_BPS must be between 0 and 999")
        if self.finflow_environment not in {"sandbox", "live"}:
            raise ConfigError("AUTOPRINT_V4_FINFLOW_ENVIRONMENT must be 'sandbox' or 'live'")
        if self.finflow_backend == "fake":
            if self.environment == "production":
                raise ConfigError("the pretend payment service is for development and tests only")
            if len(self.finflow_secret) < 32:
                raise ConfigError("AUTOPRINT_V4_FINFLOW_WEBHOOK_SECRET (at least 32 characters) or AUTOPRINT_V4_SIGNING_KEY "
                                  "is required for the pretend payment service")
        if self.finflow_backend == "http":
            local = self.finflow_url.startswith(("http://127.0.0.1", "http://localhost")) and self.environment != "production"
            if not (self.finflow_url.startswith("https://") or local):
                raise ConfigError("AUTOPRINT_V4_FINFLOW_URL must be an https address (http only for localhost, outside production)")
            if not self.finflow_service_key:
                raise ConfigError("AUTOPRINT_V4_FINFLOW_SERVICE_KEY is required for online payments")
            if len(self.finflow_webhook_secret) < 32:
                raise ConfigError("AUTOPRINT_V4_FINFLOW_WEBHOOK_SECRET must be at least 32 characters")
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
        finflow_backend=e.get("AUTOPRINT_V4_FINFLOW_BACKEND", "off").strip().lower(),
        finflow_url=e.get("AUTOPRINT_V4_FINFLOW_URL", "").rstrip("/"),
        finflow_service_key=e.get("AUTOPRINT_V4_FINFLOW_SERVICE_KEY", ""),
        finflow_webhook_secret=e.get("AUTOPRINT_V4_FINFLOW_WEBHOOK_SECRET", ""),
        finflow_environment=e.get("AUTOPRINT_V4_FINFLOW_ENVIRONMENT", "sandbox").strip().lower(),
        razorpay_key_id=e.get("RAZORPAY_KEY_ID", "").strip(),
        razorpay_key_secret=e.get("RAZORPAY_KEY_SECRET", "").strip(),
        razorpay_webhook_secret=e.get("RAZORPAY_WEBHOOK_SECRET", "").strip(),
        razorpay_fee_bps=int(e.get("AUTOPRINT_V4_RAZORPAY_FEE_BPS", "236") or 236),
        contact_key=e.get("AUTOPRINT_V4_CONTACT_KEY", "").strip(),
    ).validate()
