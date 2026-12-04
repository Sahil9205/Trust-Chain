"""Shared test fixtures."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.domain.loan import LoanDomainPack
from app.main import create_app
from app.models.application import Application
from app.models.policy import PolicyPack

SETTINGS_ENV_VARS = (
    "APP_ENV",
    "LLM_PROVIDER",
    "ANTHROPIC_API_KEY",
    "LLM_MODEL",
    "DB_PATH",
    "DATA_DIR",
    "RESULTS_DIR",
    "POLICY_PACK_PATH",
    "CORS_ORIGINS",
)

SHIPPED_POLICY_PACK = REPO_ROOT / "policy_packs" / "loan_v1.yaml"
AS_OF = datetime(2026, 11, 2, 10, 30, tzinfo=UTC)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove settings variables from the environment so tests see only the defaults."""
    for name in SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def settings(clean_env: None) -> Settings:
    """Default settings, ignoring any developer `.env` file."""
    return Settings(_env_file=None)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def policy_pack_data() -> dict[str, Any]:
    """The shipped policy pack as plain data. A fresh copy per test, safe to modify."""
    return yaml.safe_load(SHIPPED_POLICY_PACK.read_text(encoding="utf-8"))


@pytest.fixture
def policy_pack(policy_pack_data: dict[str, Any]) -> PolicyPack:
    return PolicyPack.model_validate(policy_pack_data)


@pytest.fixture
def loan_domain(policy_pack: PolicyPack) -> LoanDomainPack:
    return LoanDomainPack(policy_pack)


@pytest.fixture
def make_application() -> Callable[..., Application]:
    """Build a valid application, overriding only the fields a test cares about."""

    def _make(**overrides: Any) -> Application:
        fields: dict[str, Any] = {
            "application_id": "T-0001",
            "requested_amount": 300_000,
            "tenor_months": 36,
            "as_of": AS_OF,
        }
        return Application(**(fields | overrides))

    return _make
