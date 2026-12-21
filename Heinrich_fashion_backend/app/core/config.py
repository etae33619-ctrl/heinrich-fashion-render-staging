from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://heinrich:heinrich@localhost:5432/heinrich_fashion"
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    db_pool_timeout_seconds: int = Field(default=30, ge=1)
    whatsapp_contact_url: str | None = None
    export_storage_dir: str = ".private-exports"
    staff_totp_encryption_key: str | None = None
    staff_public_app_origin: str = "http://127.0.0.1:5175"
    staff_session_minutes: int = Field(default=30, ge=5, le=720)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()

