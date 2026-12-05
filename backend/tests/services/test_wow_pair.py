"""Four constructed applicants, decided under the hand-written risk model (see
`conftest.meera_case` for the arithmetic).

    A  T-0001  forged slip: says 80,000, earns 40,000. v0 approves (P 0.944). Defaulted.
    B  T-0002  honest, earns 42,000. P 0.737: referred by both versions. Defaulted.
    C  T-0003  earns 150,000, score 800, ten years in the job. Approved, repaid.
    D  T-0004  earns 25,000, score 600: rejected by both versions. Defaulted.

v1 is v0 with the approval threshold raised to 0.97.
"""

import pytest

from app.audit.store import SqliteEventStore
from app.models.claim import SourceType
from app.models.learning import AttributionClass, Outcome
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.bootstrap import store_params
from app.services.decisions import TraceNotFoundError, decide, run_decision, submit_application
from app.services.wow_pair import MAX_DISTANCE, find_wow_pair, wow_pair_from_store
from app.sim.cohorts import CohortRecord
from app.sim.generator import ApplicantTruth
from tests.conftest import AS_OF, meera_case

SELF, SLIP, EMPLOYER = (
    SourceType.SELF_DECLARED,
    SourceType.SALARY_SLIP,
    SourceType.EMPLOYER_VERIFICATION,
)


def _record(
    application_id: str,
    *,
    claimed_income: float,
    true_income: float,
    tenure: int = 36,
    score: int = 680,
    emi: float = 8_000,
    outcome: Outcome,
) -> CohortRecord:
    application, claims = meera_case(
        application_id,
        income={SELF: claimed_income, SLIP: claimed_income},
        tenure={SELF: tenure, EMPLOYER: tenure},
        score=score,
        emi=emi,
    )
    truth = ApplicantTruth(
        monthly_income=true_income, tenure_months=tenure, bureau_score=score, existing_emi=emi
    )
    return CohortRecord(application=application, claims=claims, truth=truth, outcome=outcome)


A = _record("T-0001", claimed_income=80_000, true_income=40_000, outcome=Outcome.DEFAULTED)
B = _record("T-0002", claimed_income=42_000, true_income=42_000, outcome=Outcome.DEFAULTED)
C = _record(
    "T-0003",
    claimed_income=150_000,
    true_income=150_000,
    tenure=120,
    score=800,
    emi=2_000,
    outcome=Outcome.REPAID,
)
D = _record(
    "T-0004", claimed_income=25_000, true_income=25_000, score=600, outcome=Outcome.DEFAULTED
)
# A as she would be if the slip were genuine: the same file, and nothing in it is wrong.
A_HONEST = _record("T-0001", claimed_income=80_000, true_income=80_000, outcome=Outcome.DEFAULTED)


@pytest.fixture
def v1(params_v0: Params) -> Params:
    thresholds = params_v0.thresholds.model_copy(update={"theta_approve": 0.97})
    return params_v0.model_copy(
        update={"version": "v1", "parent_version": "v0", "thresholds": thresholds}
    )


def _traces(records: list[CohortRecord], params: Params) -> list[DecisionTrace]:
    return [decide(record.application, record.claims, params) for record in records]


def _search(records: list[CohortRecord], v0: Params, v1: Params):
    return find_wow_pair(records, _traces(records, v0), _traces(records, v1), v0)


def test_the_pair_is_an_evidence_failure_and_its_nearest_caught_neighbour(
    params_v0: Params, v1: Params
) -> None:
    result = _search([A, B, C, D], params_v0, v1)

    pair = result.pair
    assert pair is not None
    assert result.reason is None
    assert all(pair.criteria.values())
    assert set(pair.criteria) == {
        "a_approved_by_old_version",
        "a_defaulted",
        "a_attributed_to_evidence",
        "b_defaulted",
        "b_referred_or_rejected_by_new_version",
        "b_similar_to_a",
    }
    assert (pair.case_a.application_id, pair.case_a.old_label) == ("T-0001", DecisionLabel.APPROVE)
    assert pair.case_a.old_p_cal == pytest.approx(0.9438, abs=1e-3)
    assert pair.attribution.attribution_class is AttributionClass.UNRELIABLE_SOURCE_USED
    # B, not D: both defaulted and are held back by v1, but B is the one like A.
    assert pair.case_b.application_id == "T-0002"
    assert pair.case_b.new_label is DecisionLabel.REFER_TO_HUMAN
    assert pair.case_b.outcome is Outcome.DEFAULTED
    # A and B differ in true income only (40,000 against 42,000): EMI ratio 0.3709 against
    # 0.3532 (cohort sd 0.190) and loan-to-income 5 against 4.762 (sd 2.36), so
    # sqrt(0.093^2 + 0.101^2) = 0.137.
    assert pair.distance == pytest.approx(0.137, abs=0.005)
    assert pair.case_a.true_features["loan_to_income"] == pytest.approx(5.0)
    assert (result.old_version, result.new_version) == ("v0", "v1")
    assert (result.approved_and_defaulted, result.attributed_to_evidence) == (1, 1)
    # A herself is referred by v1, and so are B and D.
    assert result.defaulted_and_caught == 3
    assert result.best_candidate is None


def test_a_neighbour_that_is_too_far_away_is_reported_not_accepted(
    params_v0: Params, v1: Params
) -> None:
    # Without B the nearest caught defaulter is D, about 1.8 standard deviations away.
    result = _search([A, C, D], params_v0, v1)

    assert result.pair is None
    best = result.best_candidate
    assert best.case_b.application_id == "T-0004"
    assert best.distance > MAX_DISTANCE
    assert best.criteria == {
        "a_approved_by_old_version": True,
        "a_defaulted": True,
        "a_attributed_to_evidence": True,
        "b_defaulted": True,
        "b_referred_or_rejected_by_new_version": True,
        "b_similar_to_a": False,
    }
    assert result.reason == (
        "Evidence failures among the defaulted approvals: 1 of 1. But the closest defaulted "
        "applicant that the new version refers or rejects is at distance "
        f"{best.distance:.2f}, beyond the limit of 1.00."
    )


def test_an_irreducible_miss_is_not_a_case_a(params_v0: Params, v1: Params) -> None:
    result = _search([A_HONEST, B, C, D], params_v0, v1)

    assert result.pair is None
    assert (result.approved_and_defaulted, result.attributed_to_evidence) == (1, 0)
    assert result.reason == (
        "1 applicant approved under the old version defaulted, and that miss is "
        "attributed to IRREDUCIBLE_RISK: it is not an evidence failure."
    )
    best = result.best_candidate
    assert best.attribution.attribution_class is AttributionClass.IRREDUCIBLE_RISK
    assert best.case_a.application_id == "T-0001"
    assert best.criteria["a_approved_by_old_version"] and best.criteria["a_defaulted"]
    assert not best.criteria["a_attributed_to_evidence"]


def test_an_applicant_is_not_paired_with_herself(params_v0: Params, v1: Params) -> None:
    # A is the only defaulter. v1 refers her, but she cannot be her own case B.
    result = _search([A, C], params_v0, v1)

    assert result.pair is None
    assert result.defaulted_and_caught == 1
    assert "no other defaulted applicant" in result.reason
    assert (result.best_candidate.case_b, result.best_candidate.distance) == (None, None)
    assert not result.best_candidate.criteria["b_defaulted"]


def test_no_approved_applicant_defaulted(params_v0: Params, v1: Params) -> None:
    result = _search([B, C, D], params_v0, v1)

    assert (result.pair, result.best_candidate) == (None, None)
    assert result.approved_and_defaulted == 0
    assert result.reason == "No applicant approved under the old version defaulted."


def test_every_applicant_must_be_decided_under_both_versions(params_v0: Params, v1: Params) -> None:
    records = [A, B, C, D]

    with pytest.raises(ValueError, match="without a decision under both versions: \\['T-0004'\\]"):
        find_wow_pair(records, _traces(records, params_v0), _traces(records[:3], v1), params_v0)
    with pytest.raises(ValueError, match="at least one applicant"):
        find_wow_pair([], [], [], params_v0)


def test_search_on_the_decisions_stored_in_the_log(
    store: SqliteEventStore, params_v0: Params, v1: Params
) -> None:
    records = [A, B, C, D]
    store_params(store, params_v0, AS_OF)
    for record in records:
        submit_application(store, record.application, record.claims, AS_OF)
        run_decision(store, record.application.application_id, "v0", AS_OF)

    # v1 has not decided anybody yet.
    store_params(store, v1, AS_OF)
    with pytest.raises(TraceNotFoundError):
        wow_pair_from_store(store, records, params_v0, "v1")

    for record in records:
        run_decision(store, record.application.application_id, "v1", AS_OF)
    result = wow_pair_from_store(store, records, params_v0, "v1")

    assert result == _search(records, params_v0, v1)
    assert result.pair.case_b.application_id == "T-0002"
