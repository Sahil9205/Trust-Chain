"""The three cohorts of the experiment: building, saving, loading and summarising them.

    S  history     the applications the system starts with
    L  learning    decided, then their outcomes and audits drive the learning loop
    H  held-out    evaluation only; never used to fit or tune anything

A cohort is fully determined by its seed and the `SimConfig`. Truth, outcomes and each
source draw from separate random streams, so changing one source's noise model leaves the
applicants and the other sources' claims untouched.
"""

import hashlib
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict

from app.domain.base import rule_satisfied
from app.domain.loan import LoanDomainPack
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.models.learning import Outcome
from app.models.policy import Severity
from app.sim.generator import (
    NOISE_SD,
    ApplicantTruth,
    SimConfig,
    default_probability,
    sample_truth_batch,
    solve_b0,
)
from app.sim.sources import SOURCE_CLASSES, SimulatedSource


class CohortSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    size: int
    seed: int
    purpose: str
    # as_of of the first application; the cohorts follow each other in time.
    first_as_of: datetime


APPLICATION_SPACING = timedelta(hours=3)

COHORTS: dict[str, CohortSpec] = {
    "S": CohortSpec(
        name="S",
        size=800,
        seed=5_011,
        purpose="history",
        first_as_of=datetime(2026, 5, 1, 9, tzinfo=UTC),
    ),
    "L": CohortSpec(
        name="L",
        size=300,
        seed=5_023,
        purpose="learning",
        first_as_of=datetime(2026, 8, 10, 9, tzinfo=UTC),
    ),
    "H": CohortSpec(
        name="H",
        size=300,
        seed=5_039,
        purpose="held-out evaluation",
        first_as_of=datetime(2026, 9, 17, 9, tzinfo=UTC),
    ),
}

# The cohort that nothing may be fitted or tuned on. The learning services refuse its
# outcomes and its true values.
HELD_OUT_COHORT = "H"


def cohort_of(application_id: str) -> str:
    """The cohort an application id belongs to: the part before the first "-"."""
    return application_id.split("-", 1)[0]


# Thresholds that tell a noise event from honest error when comparing a claim with the
# truth. Each lies in the gap between the two bands of the noise model in `sim.sources`:
# honest income error is at most 3%, inflation and forgery start at 15% and 20%; honest EMI
# error is at most 3%, understatement hides at least 30%; a fresh bureau report is at most
# 30 days old, a stale one at least 180.
INCOME_OVERSTATED_RATIO = 1.09
EMI_UNDERSTATED_RATIO = 0.85
BUREAU_STALE_DAYS = 90


class CohortRecord(BaseModel):
    """One line of a cohort file. `truth` and `outcome` are ground truth: only `sim` and
    the services that publish outcome and verification events may read them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    application: Application
    claims: tuple[Claim, ...]
    truth: ApplicantTruth
    outcome: Outcome


def build_cohort(
    spec: CohortSpec, config: SimConfig | None = None, size: int | None = None
) -> list[CohortRecord]:
    """Generate a cohort. `size` overrides the spec's size (used for quick runs and tests)."""
    config = config or SimConfig()
    n = spec.size if size is None else size
    if n <= 0:
        raise ValueError("cohort size must be positive")

    streams = np.random.SeedSequence(spec.seed).spawn(2 + len(SOURCE_CLASSES))
    truth_rng, outcome_rng, *source_rngs = (np.random.default_rng(stream) for stream in streams)

    batch = sample_truth_batch(truth_rng, n, config)
    noise = outcome_rng.normal(0, NOISE_SD, n)
    defaulted = outcome_rng.random(n) < default_probability(batch, solve_b0(config), noise)

    width = max(4, len(str(n)))
    applications: list[Application] = []
    world: dict[str, ApplicantTruth] = {}
    for i in range(n):
        application = Application(
            application_id=f"{spec.name}-{i + 1:0{width}d}",
            requested_amount=float(batch.requested_amount[i]),
            tenor_months=int(batch.tenor_months[i]),
            annual_rate=config.annual_rate,
            as_of=spec.first_as_of + i * APPLICATION_SPACING,
        )
        applications.append(application)
        world[application.application_id] = ApplicantTruth(
            monthly_income=float(batch.monthly_income[i]),
            tenure_months=int(batch.tenure_months[i]),
            bureau_score=int(batch.bureau_score[i]),
            existing_emi=float(batch.existing_emi[i]),
        )

    sources: list[SimulatedSource] = [
        source_class(world, rng)
        for source_class, rng in zip(SOURCE_CLASSES, source_rngs, strict=True)
    ]
    return [
        CohortRecord(
            application=application,
            claims=tuple(claim for source in sources for claim in source.fetch(application)),
            truth=world[application.application_id],
            outcome=Outcome.DEFAULTED if defaulted[i] else Outcome.REPAID,
        )
        for i, application in enumerate(applications)
    ]


def save_cohort(records: Iterable[CohortRecord], path: Path) -> str:
    """Write one JSON object per line and return the file's SHA-256.

    Written as bytes with "\\n" line ends, so the same cohort has the same hash on every OS.
    """
    content = "".join(record.model_dump_json() + "\n" for record in records).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def load_cohort(path: Path) -> list[CohortRecord]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"Cohort file {path} does not exist. Run the 'seed' command first."
        ) from error
    return [CohortRecord.model_validate_json(line) for line in lines if line.strip()]


class CohortSummary(BaseModel):
    """Descriptive statistics of a cohort, computed from its records. All values are shares
    in [0, 1]. Used by the `seed` command to show the cohort matches its specification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    size: int
    default_rate: float
    # Share of applicants for whom the source produced at least one claim.
    availability: dict[SourceType, float]
    # Share of the claims concerned that carry each distortion.
    noise_events: dict[str, float]
    # Share of applicants whose true values break each policy rule.
    rule_failures: dict[str, float]
    any_hard_rule_failure: float


def _share(flags: Sequence[bool]) -> float:
    """Share of true flags; 0 when there is nothing to count."""
    return sum(flags) / len(flags) if flags else 0.0


def summarize(records: Sequence[CohortRecord], domain: LoanDomainPack) -> CohortSummary:
    if not records:
        raise ValueError("cannot summarise an empty cohort")

    present: dict[SourceType, list[bool]] = {source_type: [] for source_type in SourceType}
    events: dict[str, list[bool]] = {
        "self_income_inflated": [],
        "self_tenure_inflated": [],
        "self_emi_understated": [],
        "slip_forged": [],
        "bureau_stale": [],
    }
    failures: dict[str, list[bool]] = {rule.id: [] for rule in domain.policy.rules}
    any_hard_failure: list[bool] = []

    for record in records:
        truth = record.truth
        by_source = {(claim.source_type, claim.attribute): claim for claim in record.claims}
        seen = {claim.source_type for claim in record.claims}
        for source_type in SourceType:
            present[source_type].append(source_type in seen)

        claim = by_source.get((SourceType.SELF_DECLARED, Attribute.MONTHLY_INCOME))
        if claim is not None:
            events["self_income_inflated"].append(
                claim.value > truth.monthly_income * INCOME_OVERSTATED_RATIO
            )
        claim = by_source.get((SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS))
        if claim is not None:
            events["self_tenure_inflated"].append(claim.value > truth.tenure_months)
        claim = by_source.get((SourceType.SELF_DECLARED, Attribute.EXISTING_EMI))
        # With no existing EMI there is nothing to understate, so those applicants are left out.
        if claim is not None and truth.existing_emi > 0:
            events["self_emi_understated"].append(
                claim.value < truth.existing_emi * EMI_UNDERSTATED_RATIO
            )
        claim = by_source.get((SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME))
        if claim is not None:
            events["slip_forged"].append(
                claim.value > truth.monthly_income * INCOME_OVERSTATED_RATIO
            )
        claim = by_source.get((SourceType.BUREAU_API, Attribute.BUREAU_SCORE))
        if claim is not None:
            age = record.application.as_of - claim.observed_at
            events["bureau_stale"].append(age.days > BUREAU_STALE_DAYS)

        features = domain.features(record.application, truth.values())
        failed_hard = False
        for rule in domain.policy.rules:
            failed = not rule_satisfied(rule, features[rule.feature])
            failures[rule.id].append(failed)
            failed_hard = failed_hard or (failed and rule.severity is Severity.HARD)
        any_hard_failure.append(failed_hard)

    return CohortSummary(
        size=len(records),
        default_rate=_share([record.outcome is Outcome.DEFAULTED for record in records]),
        availability={source_type: _share(flags) for source_type, flags in present.items()},
        noise_events={name: _share(flags) for name, flags in events.items()},
        rule_failures={rule_id: _share(flags) for rule_id, flags in failures.items()},
        any_hard_rule_failure=_share(any_hard_failure),
    )
