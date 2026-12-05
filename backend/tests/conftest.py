"""Shared test fixtures."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from app.audit.store import SqliteEventStore
from app.config import REPO_ROOT, Settings
from app.domain.base import load_policy_pack
from app.domain.loan import ATTRIBUTE_UNITS, FEATURE_NAMES, LoanDomainPack
from app.domain.registry import domain_pack_for
from app.main import create_app
from app.models.application import Application
from app.models.artifacts import RiskModelArtifact
from app.models.claim import Attribute, Claim, SourceType
from app.models.params import Params
from app.models.policy import PolicyPack
from app.models.trace import DecisionTrace
from app.services.bootstrap import build_params_v0, train_risk_model
from app.services.decisions import decide
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort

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

# The source id each source type uses in the simulator.
SOURCE_IDS: dict[SourceType, str] = {
    SourceType.SELF_DECLARED: "application_form",
    SourceType.SALARY_SLIP: "salary_slip",
    SourceType.ITR: "itr",
    SourceType.EMPLOYER_VERIFICATION: "employer_hr",
    SourceType.BUREAU_API: "bureau_api",
}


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


def make_claim(
    source_type: SourceType,
    attribute: Attribute,
    value: float,
    *,
    age_days: float = 0,
    application_id: str = "T-0001",
) -> Claim:
    """A claim observed `age_days` before `AS_OF`, from the usual source id of its type."""
    return Claim.create(
        application_id=application_id,
        attribute=attribute,
        value=value,
        unit=ATTRIBUTE_UNITS[attribute],
        source_id=SOURCE_IDS[source_type],
        source_type=source_type,
        observed_at=AS_OF - timedelta(days=age_days),
        raw_ref=f"{SOURCE_IDS[source_type]}:test",
    )


@pytest.fixture
def risk_model() -> RiskModelArtifact:
    """A hand-written risk model, so expected probabilities can be worked out on paper.

    At the feature means the logit is the intercept, 2.0, and P(repay) = 0.8808. A higher
    EMI ratio or loan-to-income lowers it; a higher bureau score or tenure raises it.
    """
    return RiskModelArtifact(
        feature_names=FEATURE_NAMES,
        coefficients=(-1.0, 1.0, 0.2, -0.1),
        intercept=2.0,
        means=(0.30, 700.0, 36.0, 4.0),
        scales=(0.10, 50.0, 30.0, 2.0),
        n_samples=800,
        n_repaid=680,
    )


@pytest.fixture
def params_v0(policy_pack: PolicyPack, risk_model: RiskModelArtifact) -> Params:
    """Version 0 parameters: the shipped pack's priors and the hand-written risk model."""
    return build_params_v0(policy_pack, risk_model, AS_OF)


def rohan_case(
    application_id: str = "T-0001", *, employer_tenure: float = 8, bureau_score: float = 760
) -> tuple[Application, tuple[Claim, ...]]:
    """The Rohan case from the Phase 2 document: a healthy applicant who says he has been
    in his job for 36 months, while his employer confirms 8. Under the shipped pack and
    the hand-written risk model he is referred (the SOFT tenure rule fails).

    The two arguments give the other labels from the same applicant: an employer who
    confirms 36 months makes him an approval, and a bureau score of 600 a rejection.
    """
    application = Application(
        application_id=application_id,
        requested_amount=200_000,
        tenor_months=36,
        annual_rate=0.14,
        as_of=AS_OF,
    )

    def claim(source: SourceType, attribute: Attribute, value: float, age_days: float) -> Claim:
        return make_claim(
            source, attribute, value, age_days=age_days, application_id=application_id
        )

    claims = (
        claim(SourceType.SELF_DECLARED, Attribute.MONTHLY_INCOME, 80_000, 0),
        claim(SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS, 36, 0),
        claim(SourceType.SELF_DECLARED, Attribute.EXISTING_EMI, 5_000, 0),
        claim(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 80_500, 12),
        claim(SourceType.EMPLOYER_VERIFICATION, Attribute.TENURE_MONTHS, employer_tenure, 3),
        claim(SourceType.BUREAU_API, Attribute.BUREAU_SCORE, bureau_score, 5),
        claim(SourceType.BUREAU_API, Attribute.EXISTING_EMI, 5_100, 5),
    )
    return application, claims


@pytest.fixture
def rohan() -> tuple[Application, tuple[Claim, ...]]:
    return rohan_case()


@pytest.fixture
def store(tmp_path: Path) -> SqliteEventStore:
    """An empty audit log in its own temporary database file."""
    return SqliteEventStore(tmp_path / "audit.db")


@pytest.fixture
def rohan_trace(rohan: tuple[Application, tuple[Claim, ...]], params_v0: Params) -> DecisionTrace:
    """The full trace of the Rohan case under the hand-written version 0."""
    application, claims = rohan
    return decide(application, claims, params_v0)


@pytest.fixture(scope="session")
def cohort_s() -> list[CohortRecord]:
    """Cohort S exactly as `seed` generates it. Built once per test session."""
    return build_cohort(COHORTS["S"])


@pytest.fixture(scope="session")
def trained_params(cohort_s: list[CohortRecord]) -> Params:
    """Version 0 with the risk model really trained on cohort S."""
    policy = load_policy_pack(SHIPPED_POLICY_PACK)
    risk_model = train_risk_model(cohort_s, domain_pack_for(policy))
    return build_params_v0(policy, risk_model, AS_OF)
