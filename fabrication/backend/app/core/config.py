from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables prefixed FAB_."""

    model_config = SettingsConfigDict(env_prefix="FAB_", env_file=".env", extra="ignore")

    app_name: str = "Spatial BIM Fabrication"
    database_url: str = "sqlite:///./spatialbim_fab.db"
    secret_key: str = "dev-secret-change-me"
    access_token_minutes: int = 12 * 60
    # comma-separated; kept as a string so a plain .env value parses
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    ingest_api_key: str = "dev-ingest-key"
    seed_demo: bool = True
    admin_email: str = "admin@spatialbim.com"
    admin_password: str = "admin"

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
