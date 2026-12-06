"""Application configuration for SENTINEL backend."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


def _parse_csv_env(name: str, default: str) -> List[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


_INSECURE_PLACEHOLDER_KEYS = {"changeme", "secret", "dev-key", "test-key", "sentinel-dev-key", "replace-me"}


class Settings(BaseModel):
    """Runtime settings loaded from environment variables with safe defaults."""

    app_name: str = "SENTINEL"
    app_version: str = "0.1.0"
    api_prefix: str = "/api/v1"
    environment: str = Field(default_factory=lambda: os.getenv("SENTINEL_ENV", "development"))

    # Database (SQLite WAL by default; PostgreSQL supported via DATABASE_URL)
    database_url: str = Field(
        default_factory=lambda: os.getenv("SENTINEL_DATABASE_URL", "sqlite:///data/sentinel.db")
    )
    sqlite_busy_timeout_ms: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_SQLITE_BUSY_TIMEOUT_MS", "5000"))
    )

    # Paths
    models_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("SENTINEL_MODELS_DIR", "models"))
    )
    fallback_models_dir: Optional[Path] = Field(
        default_factory=lambda: (
            Path(os.environ["SENTINEL_FALLBACK_MODELS_DIR"])
            if os.getenv("SENTINEL_FALLBACK_MODELS_DIR")
            else None
        )
    )
    allow_silent_model_fallback: bool = False  # Must remain False per Section 10
    policies_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("SENTINEL_POLICIES_DIR", "policies"))
    )
    adversarial_data_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("SENTINEL_ADVERSARIAL_PATH", "data/adversarial/adversarial_suite.jsonl")
        )
    )

    # Compliance & Safety Defaults
    permitted_calling_hour_start: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_CALL_HOUR_START", "8"))
    )
    permitted_calling_hour_end: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_CALL_HOUR_END", "19"))
    )
    fail_closed_on_mandatory_error: bool = True
    max_context_turns: int = 12
    nlp_timeout_ms: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_NLP_TIMEOUT_MS", "1500"))
    )

    # Security, Privacy & HTTP Controls
    cors_origins: List[str] = Field(
        default_factory=lambda: _parse_csv_env(
            "SENTINEL_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        )
    )
    max_request_bytes: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_MAX_REQUEST_BYTES", "65536"))
    )
    api_key: Optional[str] = Field(
        default_factory=lambda: os.getenv("SENTINEL_API_KEY") or None
    )
    require_gateway_auth_when_key_set: bool = Field(
        default_factory=lambda: os.getenv("SENTINEL_REQUIRE_GATEWAY_AUTH", "false").lower() == "true"
    )
    redact_pii_at_rest: bool = Field(
        default_factory=lambda: os.getenv("SENTINEL_REDACT_PII", "true").lower() != "false"
    )
    audit_retention_days: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_AUDIT_RETENTION_DAYS", "365"))
    )
    conversation_retention_days: int = Field(
        default_factory=lambda: int(os.getenv("SENTINEL_CONVERSATION_RETENTION_DAYS", "90"))
    )

    model_config = {"arbitrary_types_allowed": True}

    @model_validator(mode="after")
    def _validate_security_and_retention(self) -> "Settings":
        env = self.environment.strip().lower()
        if self.conversation_retention_days < 1 or self.audit_retention_days < 1:
            raise ValueError("Retention days must be positive integers (>= 1).")
        if self.max_request_bytes < 1024:
            raise ValueError("max_request_bytes must be at least 1024 bytes.")
        if env == "production":
            if self.allow_silent_model_fallback:
                raise ValueError("allow_silent_model_fallback cannot be enabled in production.")
            if not self.api_key or len(self.api_key.strip()) < 16:
                raise ValueError(
                    "SENTINEL_API_KEY (minimum 16 characters) is required when SENTINEL_ENV='production'."
                )
            if self.api_key.strip().lower() in _INSECURE_PLACEHOLDER_KEYS:
                raise ValueError("SENTINEL_API_KEY cannot use a weak/default placeholder in production.")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin '*' is prohibited when SENTINEL_ENV='production'.")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
