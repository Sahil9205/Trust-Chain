"""Application configuration, read from environment variables and an optional `.env` file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> repository root. Relative paths in settings resolve against it,
# so the app behaves the same whether it is started from the root or from backend/.
REPO_ROOT = Path(__file__).resolve().parents[2]

AppEnv = Literal["dev", "prod"]
LLMProvider = Literal["mock", "anthropic"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    app_env: AppEnv = "dev"
    llm_provider: LLMProvider = "mock"
    anthropic_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    db_path: Path = Path("data/trustchain.db")
    data_dir: Path = Path("data")
    results_dir: Path = Path("results")
    policy_pack_path: Path = Path("policy_packs/loan_v1.yaml")
    cors_origins: str = "http://localhost:3000"

    @field_validator("db_path", "data_dir", "results_dir", "policy_pack_path")
    @classmethod
    def _resolve_against_repo_root(cls, value: Path) -> Path:
        return value if value.is_absolute() else REPO_ROOT / value

    @property
    def cohorts_dir(self) -> Path:
        return self.data_dir / "cohorts"

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
