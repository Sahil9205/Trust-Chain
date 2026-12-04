import pytest

from app.engine.confidence import score_confidence
from app.models.claim import Attribute, SourceType
from app.models.policy import PolicyPack, ToleranceKind
from app.models.trace import (
    ConflictRecord,
    Detector,
    MissingItem,
    ResolutionMethod,
    ResolvedAttribute,
)

INCOME = Attribute.MONTHLY_INCOME
TENURE = Attribute.TENURE_MONTHS
SCORE = Attribute.BUREAU_SCORE
EMI = Attribute.EXISTING_EMI


def _resolved(attribute: Attribute, reliability: float) -> ResolvedAttribute:
    return ResolvedAttribute(
        attribute=attribute,
        value=1,
        resolved_from_claim_id="clm_000000000000",
        source_type=SourceType.SELF_DECLARED,
        effective_reliability=reliability,
        method=ResolutionMethod.SINGLE_SOURCE,
    )


def _conflict(attribute: Attribute, *, ambiguous: bool = False) -> ConflictRecord:
    return ConflictRecord(
        attribute=attribute,
        claim_ids=("clm_000000000000", "clm_111111111111"),
        detector=Detector.NUMERIC,
        difference=1,
        difference_kind=ToleranceKind.ABSOLUTE,
        tolerance=0.5,
        ambiguous=ambiguous,
    )


def _missing(item_id: str, attribute: Attribute, penalty: float) -> MissingItem:
    return MissingItem(
        id=item_id,
        attribute=attribute,
        expected_sources=(SourceType.SALARY_SLIP,),
        why_it_matters="",
        confidence_penalty=penalty,
    )


# Every attribute resolved from its best source at the pack's priors.
WELL_EVIDENCED = [
    _resolved(INCOME, 0.90),
    _resolved(TENURE, 0.85),
    _resolved(SCORE, 0.90),
    _resolved(EMI, 0.90),
]


def test_confidence_components_sum(policy_pack: PolicyPack) -> None:
    confidence = score_confidence(
        WELL_EVIDENCED,
        [_conflict(TENURE), _conflict(INCOME, ambiguous=True)],
        [_missing("tenure_verified", TENURE, 0.10)],
        policy_pack.confidence,
    )

    parts = confidence.components
    # weight * reliability: 0.35 * 0.90, 0.15 * 0.85, 0.30 * 0.90, 0.20 * 0.90
    assert parts.coverage == pytest.approx({INCOME: 0.315, TENURE: 0.1275, SCORE: 0.27, EMI: 0.18})
    assert parts.coverage_weighted_reliability == pytest.approx(0.8925)
    assert parts.conflict_penalty == pytest.approx(0.10)  # 0.05 for each of two attributes
    assert parts.ambiguity_penalty == pytest.approx(0.10)
    assert parts.missing_penalty == pytest.approx(0.10)
    # 0.8925 - 0.10 - 0.10 - 0.10
    assert confidence.score == pytest.approx(0.5925)
    # Whatever the numbers, the score is reproducible from the stored components.
    assert confidence.score == pytest.approx(
        parts.coverage_weighted_reliability
        - parts.conflict_penalty
        - parts.ambiguity_penalty
        - parts.missing_penalty
    )


def test_clean_evidence_has_no_penalties(policy_pack: PolicyPack) -> None:
    confidence = score_confidence(WELL_EVIDENCED, [], [], policy_pack.confidence)

    parts = confidence.components
    assert (parts.conflict_penalty, parts.ambiguity_penalty, parts.missing_penalty) == (0, 0, 0)
    assert confidence.score == pytest.approx(0.8925)


def test_ambiguity_is_penalised_once_however_many_conflicts_are_ambiguous(
    policy_pack: PolicyPack,
) -> None:
    conflicts = [_conflict(INCOME, ambiguous=True), _conflict(TENURE, ambiguous=True)]

    confidence = score_confidence(WELL_EVIDENCED, conflicts, [], policy_pack.confidence)

    assert confidence.components.ambiguity_penalty == pytest.approx(0.10)
    assert confidence.score == pytest.approx(0.8925 - 0.10 - 0.10)


def test_attribute_with_no_claim_contributes_nothing(policy_pack: PolicyPack) -> None:
    confidence = score_confidence([_resolved(INCOME, 0.60)], [], [], policy_pack.confidence)

    # Only income is known, from the applicant: 0.35 * 0.60.
    assert confidence.components.coverage == pytest.approx(
        {INCOME: 0.21, TENURE: 0, SCORE: 0, EMI: 0}
    )
    assert confidence.score == pytest.approx(0.21)


def test_score_does_not_go_below_zero(policy_pack: PolicyPack) -> None:
    missing = [
        _missing("income_verified", INCOME, 0.15),
        _missing("tenure_verified", TENURE, 0.10),
        _missing("bureau_score_present", SCORE, 0.30),
    ]

    confidence = score_confidence([_resolved(INCOME, 0.60)], [], missing, policy_pack.confidence)

    # 0.21 - 0.55 would be -0.34. The components keep the real figures.
    assert confidence.score == 0
    assert confidence.components.missing_penalty == pytest.approx(0.55)
