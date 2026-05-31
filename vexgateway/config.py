"""Configuration management for VexGateway.

Declares Pydantic Settings classes to load and validate variables from the environment.
"""

import os
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """VexGateway Configuration settings loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    vexgateway_port: int = 8768
    vexgateway_db_path: str = "~/.vexgateway/vexgateway.db"
    vexgateway_log_level: str = "INFO"
    vexgateway_default_timeout_seconds: int = 30
    vexgateway_default_max_retries: int = 1
    vexgateway_enable_fallback: bool = True
    vexgateway_enable_usage_metering: bool = True
    vexgateway_enable_health_checks: bool = True
    vexgateway_vercel_base_url: str = "https://ai-gateway.vercel.sh"
    vexgateway_vercel_api_key: str = ""
    vexgateway_openai_compatible_base_url: str = "http://127.0.0.1:1234/v1"
    vexgateway_openai_compatible_api_key: str = ""
    vexgateway_anthropic_compatible_base_url: str = ""
    vexgateway_anthropic_compatible_api_key: str = ""

    @field_validator("vexgateway_db_path", mode="after")
    @classmethod
    def expand_db_path(cls, v: str) -> str:
        """Expand user home directory symbol (~) in db path."""
        return os.path.abspath(os.path.expanduser(v))

    @field_validator(
        "vexgateway_default_timeout_seconds", "vexgateway_default_max_retries"
    )
    @classmethod
    def validate_non_negative(cls, v: int) -> int:
        """Ensure configurations are non-negative values."""
        if v < 0:
            raise ValueError("Value must be non-negative")
        return v


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
