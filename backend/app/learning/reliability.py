"""Updating source reliabilities from verification audits.

A reliability is a Beta(alpha, beta) distribution per (source type, attribute). An audit
establishes an applicant's true values. Every claim made about that applicant is then
either correct (within the attribute's tolerance of the truth) and adds 1 to alpha, or
wrong and adds 1 to beta.

All of the applicant's claims count, not only the ones the engine resolved to: a source
that lost a conflict and was right has earned trust all the same.

The caller must pass randomly audited applicants only. Applicants picked because their
loan went bad would make every source look worse than it is.
"""

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from app.domain.base import within_tolerance
from app.models.claim import Attribute, Claim, SourceType
from app.models.evidence import Reliability
from app.models.policy import Tolerance

SourceKey = tuple[SourceType, Attribute]


class AuditedApplicant(NamedTuple):
    """The claims collected for one applicant and the true values an audit established."""

    claims: Sequence[Claim]
    truth: Mapping[Attribute, float]


class AuditCount(NamedTuple):
    correct: int = 0
    wrong: int = 0


def claim_is_correct(
    claim: Claim, truth: Mapping[Attribute, float], tolerances: Mapping[Attribute, Tolerance]
) -> bool | None:
    """Whether the claim agrees with the truth. None when the audit did not establish
    the attribute the claim is about, so nothing can be said."""
    if claim.attribute not in truth or claim.attribute not in tolerances:
        # Missing from the audit, or a text attribute (no numeric tolerance).
        return None
    return within_tolerance(
        tolerances[claim.attribute], claim.numeric_value, truth[claim.attribute]
    )


def count_audit_results(
    audited: Sequence[AuditedApplicant], tolerances: Mapping[Attribute, Tolerance]
) -> dict[SourceKey, AuditCount]:
    """Per (source type, attribute): how many audited claims were correct and how many wrong."""
    counts: dict[SourceKey, AuditCount] = {}
    for applicant in audited:
        for claim in applicant.claims:
            correct = claim_is_correct(claim, applicant.truth, tolerances)
            if correct is None:
                continue
            key = (claim.source_type, claim.attribute)
            before = counts.get(key, AuditCount())
            counts[key] = (
                before._replace(correct=before.correct + 1)
                if correct
                else before._replace(wrong=before.wrong + 1)
            )
    return counts


def update_reliabilities(
    reliabilities: Sequence[Reliability],
    audited: Sequence[AuditedApplicant],
    tolerances: Mapping[Attribute, Tolerance],
) -> tuple[Reliability, ...]:
    """The reliabilities after the audits, in the order they were given.

    An audited claim from a (source type, attribute) pair that has no reliability is an
    error, as it is when deciding: the engine does not guess about unknown sources.
    """
    counts = count_audit_results(audited, tolerances)
    known = {(item.source_type, item.attribute) for item in reliabilities}
    unknown = sorted(
        f"{source.value}/{attribute.value}" for source, attribute in counts.keys() - known
    )
    if unknown:
        raise ValueError(f"audited claims from sources with no reliability: {unknown}")

    updated = []
    for item in reliabilities:
        count = counts.get((item.source_type, item.attribute), AuditCount())
        updated.append(
            item.model_copy(
                update={"alpha": item.alpha + count.correct, "beta": item.beta + count.wrong}
            )
        )
    return tuple(updated)
