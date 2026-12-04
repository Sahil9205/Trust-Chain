"""Creating the starting state: parameter version 0.

v0 is what the system knows before it has seen a single outcome of its own decisions:

- source reliabilities straight from the policy pack's priors;
- a risk model fitted on cohort S, the verified history (true attributes and outcomes);
- identity calibration;
- the policy pack's thresholds.

Cohorts L and H are never read here.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from app.config import Settings
from app.domain.base import DomainPack, initial_reliabilities, load_policy_pack
from app.domain.registry import domain_pack_for
from app.engine.risk import fit_risk_model
from app.models.artifacts import CalibrationArtifact, RiskModelArtifact
from app.models.claim import Attribute
from app.models.params import Params
from app.models.policy import PolicyPack
from app.sim.cohorts import CohortRecord, load_cohort
from app.sim.generator import Outcome

TRAINING_COHORT = "S"
INITIAL_VERSION = "v0"


def train_risk_model(records: Sequence[CohortRecord], domain: DomainPack) -> RiskModelArtifact:
    """Fit the risk model on verified records: features from the true attribute values,
    target from the observed outcome."""
    feature_rows = [
        domain.features(
            record.application,
            {
                Attribute.MONTHLY_INCOME: record.truth.monthly_income,
                Attribute.TENURE_MONTHS: record.truth.tenure_months,
                Attribute.BUREAU_SCORE: record.truth.bureau_score,
                Attribute.EXISTING_EMI: record.truth.existing_emi,
            },
        )
        for record in records
    ]
    repaid = [record.outcome is Outcome.REPAID for record in records]
    return fit_risk_model(feature_rows, repaid, domain.feature_names)


def build_params_v0(
    policy: PolicyPack, risk_model: RiskModelArtifact, created_at: datetime
) -> Params:
    return Params(
        version=INITIAL_VERSION,
        parent_version=None,
        created_at=created_at,
        reliabilities=tuple(initial_reliabilities(policy)),
        risk_model=risk_model,
        calibration=CalibrationArtifact(),
        thresholds=policy.thresholds,
        policy_pack=policy,
    )


def bootstrap_v0(settings: Settings, created_at: datetime | None = None) -> Params:
    """Load the policy pack and cohort S, train the risk model, and return `Params` v0.

    Raises `PolicyPackError` for a bad pack and `FileNotFoundError` when cohort S has not
    been generated yet (run `seed`).
    """
    policy = load_policy_pack(settings.policy_pack_path)
    domain = domain_pack_for(policy)
    history = load_cohort(settings.cohorts_dir / f"{TRAINING_COHORT}.jsonl")
    risk_model = train_risk_model(history, domain)
    return build_params_v0(policy, risk_model, created_at or datetime.now(UTC))
