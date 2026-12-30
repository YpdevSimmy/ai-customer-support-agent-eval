"""Application settings loaded from environment variables."""
from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ECOMMERCE_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    app_name: str = "NovaMart E-Commerce"
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/ecommerce"
    dummyjson_url: str = "https://dummyjson.com/products?limit=0"
    seed_random_seed: int = 42
    free_shipping_threshold_cents: int = 5000  # $50.00
    standard_shipping_cents: int = 699  # $6.99
    default_return_window_days: int = 30

    model_config = SettingsConfigDict(
        env_file=[str(PROJECT_ROOT / ".env"), str(ECOMMERCE_ROOT / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
