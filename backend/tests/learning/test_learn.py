from collections import Counter
from datetime import timedelta

import pytest

from app.engine.calibrate import MIN_OUTCOMES, fit_calibration
from app.engine.pipeline import raw_probability
from app.learning.learn import Audit, ShadowRecord, learn, next_version
from app.models.artifacts import CalibrationArtifact
from app.models.claim import NUMERIC_ATTRIBUTES
from app.models.learning import Outcome
from app.models.params import Params
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort
from tests.conftest import AS_OF

SIZE = 150
AUDITED = 40
LEARNED_AT = AS_OF + timedelta(days=30)


@pytest.fixture(scope="module")
def cohort() -> list[CohortRecord]:
    """The first 150 applicants of cohort L, as `seed` generates them."""
    return build_cohort(COHORTS["L"], size=SIZE)


@pytest.fixture(scope="module")
def shadow(cohort: list[CohortRecord]) -> list[ShadowRecord]:
    return [ShadowRecord(record.application, record.claims, record.outcome) for record in cohort]


@pytest.fixture(scope="module")
def audits(cohort: list[CohortRecord]) -> list[Audit]:
    """Audits of every third applicant among the first 120."""
    return [
        Audit(record.application.application_id, record.truth.values())
        for record in cohort[: AUDITED * 3 : 3]
    ]


def test_learn_produces_new_version(
    trained_params: Params,
    cohort: list[CohortRecord],
    shadow: list[ShadowRecord],
    audits: list[Audit],
) -> None:
    result = learn(trained_params, shadow, audits, created_at=LEARNED_AT)
    v1, diff = result.params, result.diff

    assert (v1.version, v1.parent_version, v1.created_at) == ("v1", "v0", LEARNED_AT)
    # What a learning step does not touch is carried over exactly.
    assert v1.risk_model == trained_params.risk_model
    assert v1.thresholds == trained_params.thresholds
    assert v1.policy_pack == trained_params.policy_pack

    # Every numeric claim of every audited applicant is counted once, as correct or as
    # wrong. Text claims (employment_type) have no tolerance and are not scored here.
    audited_claims = Counter(
        (claim.source_type, claim.attribute)
        for record in cohort[: AUDITED * 3 : 3]
        for claim in record.claims
        if claim.attribute in NUMERIC_ATTRIBUTES
    )
    assert len(audits) == AUDITED
    assert {
        (change.source_type, change.attribute): change.correct + change.wrong
        for change in diff.reliabilities
        if change.correct + change.wrong
    } == dict(audited_claims)
    for change in diff.reliabilities:
        before = trained_params.reliability_for(change.source_type, change.attribute)
        after = v1.reliability_for(change.source_type, change.attribute)
        assert (after.alpha, after.beta) == pytest.approx(
            (before.alpha + change.correct, before.beta + change.wrong)
        )
        assert (change.mean_before, change.mean_after) == pytest.approx((before.mean, after.mean))
    # Forty audits are enough to move what the form is trusted for.
    assert v1.reliabilities != trained_params.reliabilities

    scored = sum(
        raw_probability(record.application, record.claims, trained_params) is not None
        for record in cohort
    )
    assert v1.calibration.method == "isotonic"
    assert v1.calibration.n_samples == scored
    assert (diff.version, diff.parent_version) == ("v1", "v0")
    assert (diff.outcomes_used, diff.audits_used) == (SIZE, AUDITED)
    assert (diff.calibration_before, diff.calibration_after) == ("identity", "isotonic")
    assert (diff.calibration_outcomes, diff.calibration_note) == (scored, None)


def test_calibration_is_fitted_on_scores_under_the_new_reliabilities(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    # D12: the calibration must describe the probabilities the new version produces.
    v1 = learn(trained_params, shadow, audits, created_at=LEARNED_AT).params

    rescored = [
        (raw_probability(record.application, record.claims, v1), record.outcome)
        for record in shadow
    ]
    expected = fit_calibration(
        [p_raw for p_raw, _ in rescored if p_raw is not None],
        [outcome is Outcome.REPAID for p_raw, outcome in rescored if p_raw is not None],
    )

    assert v1.calibration == expected


def test_learn_is_a_function_of_its_inputs(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    before = trained_params.model_dump_json()

    first = learn(trained_params, shadow, audits, created_at=LEARNED_AT)
    second = learn(trained_params, shadow, audits, created_at=LEARNED_AT)

    assert first == second
    assert trained_params.model_dump_json() == before


def test_learn_first_k(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    result = learn(trained_params, shadow, audits, created_at=LEARNED_AT, k=0)

    # Nothing observed: the new version decides exactly as its parent.
    assert result.params.reliabilities == trained_params.reliabilities
    assert result.params.calibration == trained_params.calibration == CalibrationArtifact()
    assert (result.params.version, result.params.parent_version) == ("v1", "v0")
    assert (result.diff.outcomes_used, result.diff.audits_used) == (0, 0)
    assert all(change.correct + change.wrong == 0 for change in result.diff.reliabilities)
    assert "0 outcomes" in result.diff.calibration_note


def test_learning_from_the_first_k_uses_only_the_audits_among_them(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    # Applicants 1, 4, 7, 10, ... were audited: four of them are among the first ten.
    result = learn(trained_params, shadow, audits, created_at=LEARNED_AT, k=10)

    assert (result.diff.outcomes_used, result.diff.audits_used) == (10, 4)
    assert result == learn(trained_params, shadow[:10], audits[:4], created_at=LEARNED_AT)
    # A k beyond what is there means everything.
    everything = learn(trained_params, shadow, audits, created_at=LEARNED_AT)
    assert learn(trained_params, shadow, audits, created_at=LEARNED_AT, k=10_000) == everything


def test_calibration_needs_fifty_scored_outcomes(
    trained_params: Params, shadow: list[ShadowRecord]
) -> None:
    scored = [
        record
        for record in shadow
        if raw_probability(record.application, record.claims, trained_params) is not None
    ]
    assert {record.outcome for record in scored[: MIN_OUTCOMES - 1]} == set(Outcome)

    too_few = learn(trained_params, scored[: MIN_OUTCOMES - 1], [], created_at=LEARNED_AT)
    enough = learn(trained_params, scored[:MIN_OUTCOMES], [], created_at=LEARNED_AT)

    assert too_few.params.calibration.method == "identity"
    assert too_few.diff.calibration_outcomes == 0
    assert "49 outcomes with a probability; at least 50" in too_few.diff.calibration_note
    assert enough.params.calibration.method == "isotonic"
    assert enough.diff.calibration_outcomes == MIN_OUTCOMES


def test_a_fitted_calibration_is_kept_when_the_next_step_cannot_fit_one(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    v1 = learn(trained_params, shadow, audits, created_at=LEARNED_AT).params

    # Falling back to the identity would throw away what v1 had learned.
    result = learn(v1, shadow[:10], [], created_at=LEARNED_AT)

    assert (result.params.version, result.params.parent_version) == ("v2", "v1")
    assert result.params.calibration == v1.calibration
    assert (result.diff.calibration_before, result.diff.calibration_after) == (
        "isotonic",
        "isotonic",
    )
    assert "the parent's calibration is kept" in result.diff.calibration_note


def test_each_half_of_the_step_can_be_switched_off(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    full = learn(trained_params, shadow, audits, created_at=LEARNED_AT)

    calibration_only = learn(
        trained_params, shadow, audits, created_at=LEARNED_AT, learn_reliabilities=False
    )
    reliability_only = learn(
        trained_params, shadow, audits, created_at=LEARNED_AT, learn_calibration=False
    )

    assert calibration_only.params.reliabilities == trained_params.reliabilities
    assert calibration_only.params.calibration.method == "isotonic"
    assert calibration_only.diff.audits_used == 0

    assert reliability_only.params.reliabilities == full.params.reliabilities
    assert reliability_only.params.calibration == CalibrationArtifact()
    assert reliability_only.diff.audits_used == AUDITED
    assert (
        reliability_only.diff.calibration_note == "calibration was not part of this learning step"
    )


def test_an_application_listed_twice_is_rejected(
    trained_params: Params, shadow: list[ShadowRecord], audits: list[Audit]
) -> None:
    # Counted twice, one applicant would weigh double in the calibration and the audit.
    with pytest.raises(ValueError, match="more than once among the outcomes"):
        learn(trained_params, [*shadow, shadow[0]], audits, created_at=LEARNED_AT)
    with pytest.raises(ValueError, match="more than once among the audits"):
        learn(trained_params, shadow, [*audits, audits[0]], created_at=LEARNED_AT)
    with pytest.raises(ValueError, match="k must not be negative"):
        learn(trained_params, shadow, audits, created_at=LEARNED_AT, k=-1)


def test_version_names_count_up() -> None:
    assert next_version("v0") == "v1"
    assert next_version("v9") == "v10"
    for name in ("1", "version1", "v", "v-1", "v1.5"):
        with pytest.raises(ValueError, match="not a parameter version name"):
            next_version(name)
