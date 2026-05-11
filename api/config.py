"""
config.py
Application settings loaded from environment variables / .env file.
Uses pydantic-settings so every value is typed and validated at startup.
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "info"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # Absolute path to the data directory
    data_dir: Path = Path(__file__).parent.parent / "data"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


# Singleton — import this everywhere instead of instantiating Settings() again
settings = Settings()
