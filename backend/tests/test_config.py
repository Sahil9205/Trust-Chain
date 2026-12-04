import pytest
from pydantic import ValidationError

from app.config import REPO_ROOT, Settings


def test_settings_defaults_and_env_override(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    defaults = Settings(_env_file=None)

    assert defaults.app_env == "dev"
    assert defaults.is_dev
    assert defaults.llm_provider == "mock"
    assert defaults.anthropic_api_key.get_secret_value() == ""
    assert defaults.db_path == REPO_ROOT / "data" / "trustchain.db"
    assert defaults.cohorts_dir == REPO_ROOT / "data" / "cohorts"
    assert defaults.policy_pack_path == REPO_ROOT / "policy_packs" / "loan_v1.yaml"
    assert defaults.cors_origin_list == ["http://localhost:3000"]

    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")
    monkeypatch.setenv("DB_PATH", str(REPO_ROOT / "elsewhere" / "audit.db"))
    overridden = Settings(_env_file=None)

    assert overridden.app_env == "prod"
    assert not overridden.is_dev
    assert overridden.cors_origin_list == ["https://a.example", "https://b.example"]
    assert overridden.db_path == REPO_ROOT / "elsewhere" / "audit.db"


def test_settings_reject_unknown_provider(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "something-else")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
