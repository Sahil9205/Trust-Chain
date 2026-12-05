import copy

from app.engine.counterfactual import LeverKind, find_counterfactuals
from app.engine.pipeline import compute_decision_hash
from app.models.claim import Attribute, SourceType
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.decisions import decide
from tests.conftest import make_claim, rohan_case


def test_counterfactual_flips_refer_case(rohan_trace: DecisionTrace, params_v0: Params) -> None:
    result = find_counterfactuals(rohan_trace, params_v0)

    assert result.original_label is DecisionLabel.REFER_TO_HUMAN
    assert result.flipped
    tenure = next(
        scenario
        for scenario in result.scenarios
        if scenario.lever == "tenure_verified_at_threshold"
    )
    assert tenure.hypothetical is True
    assert tenure.kind is LeverKind.HYPOTHETICAL
    assert tenure.value_to == 12
    assert tenure.new_decision is not DecisionLabel.REFER_TO_HUMAN


def test_counterfactual_amount_reduction(params_v0: Params) -> None:
    # High amount vs income so the HARD EMI-ratio rule rejects; a cut should flip.
    application, _ = rohan_case("T-emi", employer_tenure=36, bureau_score=760)
    # 500k fails EMI and LTI; the −30% step (350k) is the first cut that clears both.
    application = application.model_copy(update={"requested_amount": 500_000})
    aid = "T-emi"
    claims = (
        make_claim(SourceType.SELF_DECLARED, Attribute.MONTHLY_INCOME, 40_000, application_id=aid),
        make_claim(SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS, 36, application_id=aid),
        make_claim(SourceType.SELF_DECLARED, Attribute.EXISTING_EMI, 5_000, application_id=aid),
        make_claim(
            SourceType.SALARY_SLIP,
            Attribute.MONTHLY_INCOME,
            40_000,
            age_days=10,
            application_id=aid,
        ),
        make_claim(
            SourceType.EMPLOYER_VERIFICATION,
            Attribute.TENURE_MONTHS,
            36,
            age_days=3,
            application_id=aid,
        ),
        make_claim(
            SourceType.BUREAU_API, Attribute.BUREAU_SCORE, 760, age_days=5, application_id=aid
        ),
        make_claim(
            SourceType.BUREAU_API, Attribute.EXISTING_EMI, 5_000, age_days=5, application_id=aid
        ),
    )
    trace = decide(application, claims, params_v0)
    assert trace.stages.decision.label is DecisionLabel.REJECT

    result = find_counterfactuals(trace, params_v0)
    amount_flips = [
        scenario
        for scenario in result.scenarios
        if scenario.lever == "reduce_requested_amount"
        and scenario.new_decision is not DecisionLabel.REJECT
    ]
    assert amount_flips
    # First flip is the smallest cut that works (search stops there, then ranking keeps it).
    assert amount_flips[0].relative_change == min(s.relative_change for s in amount_flips)
    assert amount_flips[0].hypothetical is False


def test_counterfactual_is_pure(rohan_trace: DecisionTrace, params_v0: Params) -> None:
    before = copy.deepcopy(rohan_trace.model_dump(mode="json"))
    before_hash = rohan_trace.decision_hash

    find_counterfactuals(rohan_trace, params_v0)

    assert rohan_trace.model_dump(mode="json") == before
    assert rohan_trace.decision_hash == before_hash
    assert compute_decision_hash(rohan_trace.stages) == before_hash


def test_conflict_swap_can_flip_rohan(rohan_trace: DecisionTrace, params_v0: Params) -> None:
    result = find_counterfactuals(rohan_trace, params_v0)
    swap = next(
        (
            scenario
            for scenario in result.scenarios
            if scenario.lever.startswith("conflict_resolved_other_way:tenure")
        ),
        None,
    )
    assert swap is not None
    assert swap.hypothetical is True
    assert swap.new_decision is DecisionLabel.APPROVE
