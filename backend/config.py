import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
# On Vercel the code folder is read-only and each request may run on a different machine, so files
# are only a short-lived cache in /tmp there (generated PDFs are also kept in the database).
RUNNING_ON_VERCEL = bool(os.environ.get("VERCEL"))
STORAGE_DIR = Path(tempfile.gettempdir()) / "romford_storage" if RUNNING_ON_VERCEL else BASE_DIR / "storage"
PDF_STORAGE_DIR = STORAGE_DIR / "pdfs"
FRONTEND_DIR = BASE_DIR / "frontend"

# Ensure local storage directories exist
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
PDF_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Central application configuration loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Romford Holidays AI Itinerary System"
    APP_ENV: str = "development"
    DEBUG: bool = True

    # Shared staff password for the hosted site (HTTP Basic sign-in). Empty = no password (local use only).
    STAFF_PASSWORD: str = ""

    # Fetch destination photos from Wikimedia Commons when generating PDFs (set false to stay offline)
    PDF_ONLINE_IMAGES: bool = True

    @field_validator("DEBUG", mode="before")
    @classmethod
    def _coerce_debug(cls, v: Any) -> bool:
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in {"1", "true", "yes", "on", "debug", "dev", "development"}
        return bool(v)

    # Database: Neon PostgreSQL only, e.g.
    # postgresql://user:password@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require
    DATABASE_URL: str = ""
    # Direct (non-pooled) Neon connection, written by `neon env pull` / `neon deploy`. This app is one long-running
    # server with its own connection pool that also creates tables, so it prefers the direct connection.
    DATABASE_URL_UNPOOLED: str = ""

    @property
    def database_url_for_app(self) -> str:
        if RUNNING_ON_VERCEL:
            # Serverless: many short-lived instances, so use Neon's pooled (PgBouncer) connection
            return self.DATABASE_URL.strip() or self.DATABASE_URL_UNPOOLED.strip()
        return self.DATABASE_URL_UNPOOLED.strip() or self.DATABASE_URL.strip()

    # AI Provider Configuration
    DEFAULT_AI_PROVIDER: str = "openai"
    FALLBACK_AI_ORDER: str = "anthropic,gemini,omniroute"

    OPENAI_API_KEY: str = ""
    OPENAI_DEFAULT_MODEL: str = "gpt-4.1-mini"

    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_DEFAULT_MODEL: str = "claude-sonnet-5-5"

    GEMINI_API_KEY: str = ""
    GEMINI_DEFAULT_MODEL: str = "gemini/gemini-3.5-flash"

    OMNIROUTE_API_KEY: str = ""
    OMNIROUTE_BASE_URL: str = "http://localhost:20128/v1"
    OMNIROUTE_DEFAULT_MODEL: str = "openai/gpt-4o-mini"
    # Comma-separated list of every model OmniRoute should offer, e.g. "model-a,model-b,model-c".
    # The first one is the default; the others are tried when it is busy or rate-limited.
    OMNIROUTE_MODELS: str = ""

    # Validation Configuration
    MAX_SELF_DRIVE_HOURS_PER_DAY: float = 5.5

    # Key used to encrypt AI provider API keys stored in the database.
    # (Older .env files call it BACKUP_ENCRYPTION_KEY; both names work.)
    APP_ENCRYPTION_KEY: str = Field(default="", validation_alias=AliasChoices("APP_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY"))

    @property
    def fallback_order_list(self) -> List[str]:
        return [p.strip().lower() for p in self.FALLBACK_AI_ORDER.split(",") if p.strip()]

    @property
    def omniroute_models_list(self) -> List[str]:
        """OmniRoute models from OMNIROUTE_MODELS; the default model is always first."""
        default = self.OMNIROUTE_DEFAULT_MODEL.strip()
        others = [m.strip() for m in self.OMNIROUTE_MODELS.split(",") if m.strip() and m.strip() != default]
        return ([default] if default else []) + list(dict.fromkeys(others))


settings = Settings()
