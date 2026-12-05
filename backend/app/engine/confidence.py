"""Stage 11: evidence confidence, a score for how complete and trustworthy the evidence is.

    score = clip(coverage-weighted reliability
                 - conflict penalty      (per attribute with contradicting claims)
                 - ambiguity penalty     (once, if any conflict is ambiguous)
                 - missing penalties     (per absent required verification),  0, 1)

It is kept separate from the repayment probability on purpose. "This applicant will
probably repay" and "we know enough to say so" are different statements, and an approval
needs both.
"""

from collections.abc import Sequence

from app.models.policy import ConfidenceConfig
from app.models.trace import (
    ConfidenceComponents,
    ConflictRecord,
    EvidenceConfidence,
    MissingItem,
    ResolvedAttribute,
)


def score_confidence(
    resolution: Sequence[ResolvedAttribute],
    conflicts: Sequence[ConflictRecord],
    missing: Sequence[MissingItem],
    config: ConfidenceConfig,
) -> EvidenceConfidence:
    """The score and every component it was computed from."""
    reliability = {item.attribute: item.effective_reliability for item in resolution}
    # Only the weighted (numeric) attributes contribute coverage. Text attributes affect
    # the score only through conflict / ambiguity penalties.
    coverage = {
        attribute: weight * reliability.get(attribute, 0.0)
        for attribute, weight in config.weights.items()
    }
    components = ConfidenceComponents(
        coverage=coverage,
        coverage_weighted_reliability=sum(coverage.values()),
        # `conflicts` holds one record per attribute, so its length is the attribute count.
        conflict_penalty=config.conflict_penalty * len(conflicts),
        ambiguity_penalty=(
            config.ambiguity_penalty if any(conflict.ambiguous for conflict in conflicts) else 0.0
        ),
        missing_penalty=sum(item.confidence_penalty for item in missing),
    )
    unclipped = (
        components.coverage_weighted_reliability
        - components.conflict_penalty
        - components.ambiguity_penalty
        - components.missing_penalty
    )
    return EvidenceConfidence(score=min(1.0, max(0.0, unclipped)), components=components)
