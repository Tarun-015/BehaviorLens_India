"""Runtime settings (secrets from .env) and source configuration (config/sources.yaml)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    data_dir: Path = PROJECT_ROOT / "data"
    config_dir: Path = PROJECT_ROOT / "config"

    author_hash_salt: SecretStr = SecretStr("change-me")
    youtube_api_key: SecretStr | None = None
    http_user_agent: str = "behaviourlens/0.2 (research project)"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def aggregates_dir(self) -> Path:
        return self.data_dir / "aggregates"

    @property
    def state_db(self) -> Path:
        return self.data_dir / "state" / "state.db"

    @property
    def brands_file(self) -> Path:
        return self.config_dir / "brands.yaml"

    @property
    def sources_file(self) -> Path:
        return self.config_dir / "sources.yaml"

    def source_config(self, source: str) -> dict[str, Any]:
        with self.sources_file.open(encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return cfg.get(source, {})


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
