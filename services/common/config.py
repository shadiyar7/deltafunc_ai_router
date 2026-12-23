"""Environment-driven settings shared across all DeltaFunc microservices."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["mock", "groq", "gemini"] = "mock"
    embedding_provider: Literal["mock", "local"] = "mock"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"

    fraud_risk_threshold: float = Field(default=80.0, ge=0.0, le=100.0)
    alert_webhook_url: str = ""

    postgres_user: str = "admin"
    postgres_password: str = "password"
    postgres_db: str = "deltafunc"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    database_url_override: str = Field(default="", alias="DATABASE_URL")
    async_database_url_override: str = Field(default="", alias="ASYNC_DATABASE_URL")

    redis_url: str = "redis://localhost:6379/0"

    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "competitor_offers"

    model_dir: Path = Path("models")
    log_level: str = "INFO"

    @property
    def sync_database_url(self) -> str:
        """Return synchronous SQLAlchemy URL (used by Celery workers)."""
        if self.database_url_override:
            return self.database_url_override
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def async_database_url(self) -> str:
        """Return asynchronous SQLAlchemy URL (used by FastAPI services)."""
        if self.async_database_url_override:
            return self.async_database_url_override
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def asyncpg_dsn(self) -> str:
        """Return plain PostgreSQL DSN for direct asyncpg connections."""
        if self.database_url_override:
            return self.database_url_override.replace("postgresql+psycopg2://", "postgresql://")
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
