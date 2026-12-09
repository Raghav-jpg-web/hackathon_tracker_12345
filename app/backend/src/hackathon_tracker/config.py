"""
Application configuration loaded from environment variables.

What is Pydantic Settings?
---------------------------
Pydantic Settings is a tool that reads environment variables from your `.env`
file and validates them. If a required variable is missing or has the wrong
format, it raises an error before the app starts — preventing silent failures.

How it works in this project:
- We define what variables we expect (e.g., DATABASE_URL, OPENAI_API_KEY).
- Pydantic reads them from the system environment or the `.env` file.
- The rest of the application imports `settings` and uses `settings.DATABASE_URL`
  instead of calling `os.environ["DATABASE_URL"]` everywhere.

Why not just use os.environ directly?
- Pydantic gives us: type validation, defaults, documentation, and error messages.
"""
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    """
    Master application settings.
    Every field maps to an environment variable of the same name.
    Fields with defaults are optional; fields without defaults are required.
    """

    # -------------------------------------------------------------------------
    # Application
    # -------------------------------------------------------------------------
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"
    BACKEND_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"

    # -------------------------------------------------------------------------
    # Security and Owner Access
    # -------------------------------------------------------------------------
    # A secret token required to access owner-only administrative endpoints.
    # Must be set before exposing any owner-only API in production.
    OWNER_API_KEY: str = ""
    SECRET_KEY: str = "change-me-in-production"

    # -------------------------------------------------------------------------
    # Database (Supabase / PostgreSQL)
    # -------------------------------------------------------------------------
    # For Supabase: use the Session Pooler URL for the main application.
    # Use the Direct connection URL for Alembic migrations.
    # Format: postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE
    DATABASE_URL: str = ""

    # Direct connection URL for Alembic migrations only (port 5432, not pooler).
    # Leave blank to fall back to DATABASE_URL.
    # Format: postgresql+psycopg://postgres:[password]@db.[ref].supabase.co:5432/postgres
    DATABASE_DIRECT_URL: str = ""

    # Supabase project credentials (for Storage/API access if needed)
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""

    # -------------------------------------------------------------------------
    # AI Provider (interchangeable)
    # -------------------------------------------------------------------------
    AI_PROVIDER: str = "openai"
    AI_MODEL: str = "gpt-4o-mini"
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    GOOGLE_API_KEY: str = ""

    # -------------------------------------------------------------------------
    # Email Notifications (interchangeable)
    # -------------------------------------------------------------------------
    EMAIL_PROVIDER: str = "resend"
    RESEND_API_KEY: str = ""
    EMAIL_FROM_ADDRESS: str = "notifications@hackathon-tracker.local"
    EMAIL_FROM_NAME: str = "Hackathon Tracker"

    # SMTP alternative
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True

    # -------------------------------------------------------------------------
    # Telegram Bot Notifications (optional)
    # -------------------------------------------------------------------------
    TELEGRAM_BOT_TOKEN: str = ""

    # -------------------------------------------------------------------------
    # Document & Visual Extraction
    # -------------------------------------------------------------------------
    DOCUMENT_STORAGE_PATH: str = "./storage/documents"
    MAX_DOWNLOAD_SIZE_BYTES: int = 20_971_520  # 20 MB default
    DOCLING_MODEL_CACHE_PATH: str = "./storage/docling_models"

    # Cloud object storage (S3-compatible)
    STORAGE_PROVIDER: str = "local"
    S3_BUCKET_NAME: str = ""
    S3_REGION: str = ""
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""

    # -------------------------------------------------------------------------
    # Background Worker (APScheduler)
    # -------------------------------------------------------------------------
    COLLECTION_INTERVAL_HOURS: int = 6
    VERIFICATION_INTERVAL_HOURS: int = 6
    NOTIFICATION_DISPATCH_INTERVAL_MINUTES: int = 5

    # -------------------------------------------------------------------------
    # CORS
    # -------------------------------------------------------------------------
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
    ]

    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if v.upper() not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {allowed}")
        return v.upper()

    @field_validator("APP_ENV")
    @classmethod
    def validate_app_env(cls, v: str) -> str:
        allowed = {"development", "testing", "production"}
        if v.lower() not in allowed:
            raise ValueError(f"APP_ENV must be one of {allowed}")
        return v.lower()

    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / ".env", _BACKEND_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def is_development(self) -> bool:
        return self.APP_ENV == "development"


def get_settings() -> Settings:
    """Create and return a Settings instance. Used for dependency injection."""
    return Settings()


# A module-level singleton for imports throughout the application.
# In tests, override this by calling get_settings() with test environment variables.
settings = get_settings()
