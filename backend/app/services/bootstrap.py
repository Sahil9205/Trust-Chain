"""Creating the starting state (parameter version 0) and reading parameter versions.

v0 is what the system knows before it has seen a single outcome of its own decisions:

- source reliabilities straight from the policy pack's priors;
- a risk model fitted on cohort S, the verified history (true attributes and outcomes);
- identity calibration;
- the policy pack's thresholds.

Cohorts L and H are never read here.

Every parameter version, v0 included, is stored whole in the audit log as a
PARAMS_UPDATED event. Decisions and replays read versions from there, never from files.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from app.audit.store import EventStore
from app.config import Settings
from app.domain.base import DomainPack, initial_reliabilities, load_policy_pack
from app.domain.registry import domain_pack_for
from app.engine.risk import fit_risk_model
from app.models.artifacts import CalibrationArtifact, RiskModelArtifact
from app.models.claim import Attribute
from app.models.events import Event, EventType, ParamsUpdated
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


# --- Parameter versions in the audit log ------------------------------------


class ParamsNotFoundError(LookupError):
    """The audit log holds no parameter version with this name (or none at all)."""


def store_params(store: EventStore, params: Params, now: datetime | None = None) -> Event:
    """Write a parameter version to the log as a PARAMS_UPDATED event.

    A version is written once and never changed: storing a version that already exists
    raises `DuplicateEventError`.
    """
    payload = ParamsUpdated(params=params).model_dump(mode="json")
    return store.append(EventType.PARAMS_UPDATED, payload, now or datetime.now(UTC))


def load_params(store: EventStore, version: str) -> Params:
    """The parameter version exactly as it was stored."""
    event = store.find(EventType.PARAMS_UPDATED, version)
    if event is None:
        raise ParamsNotFoundError(f"No parameter version {version!r} in the audit log.")
    return ParamsUpdated.model_validate(event.payload).params


def active_params(store: EventStore) -> Params:
    """The newest parameter version in the log: the one new decisions are made under."""
    event = store.head(EventType.PARAMS_UPDATED)
    if event is None:
        raise ParamsNotFoundError(
            "The audit log holds no parameter version yet. Create version 0 first."
        )
    return ParamsUpdated.model_validate(event.payload).params


def ensure_v0(store: EventStore, settings: Settings, now: datetime | None = None) -> Params:
    """The active parameters, creating and storing version 0 if the log has none.

    Only an empty log trains a model, so only then is cohort S needed. Afterwards v0 is
    read from the log and stays the same even if the policy file on disk changes.
    """
    try:
        return active_params(store)
    except ParamsNotFoundError:
        moment = now or datetime.now(UTC)
        params = bootstrap_v0(settings, created_at=moment)
        store_params(store, params, moment)
        return params
