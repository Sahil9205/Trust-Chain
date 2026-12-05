"""One learning step: from a parameter version and what was observed under it, the next one.

The order matters (decision D12):

1. Source reliabilities are updated from the random audits.
2. The applicants whose outcome is known are scored again under the new reliabilities.
   Resolution may now settle on different claims, so their raw probabilities can change.
3. The calibration is fitted on those raw probabilities and the outcomes. Fitting it on
   the old scores would calibrate a distribution the new version no longer produces.

The risk model, the thresholds and the policy pack are carried over unchanged.

Everything arrives as arguments: the applications and claims as they were recorded, the
outcomes, the audited true values, the new version's name and its timestamp. Nothing is
read or written here.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import NamedTuple

from app.engine.calibrate import MIN_OUTCOMES, fit_calibration
from app.engine.pipeline import raw_probability
from app.learning.reliability import (
    AuditCount,
    AuditedApplicant,
    count_audit_results,
    update_reliabilities,
)
from app.models.application import Application
from app.models.claim import Attribute, Claim
from app.models.evidence import Reliability
from app.models.learning import Outcome, ParamsDiff, ReliabilityChange
from app.models.params import Params


class ShadowRecord(NamedTuple):
    """An application that was decided, with the outcome observed afterwards."""

    application: Application
    claims: tuple[Claim, ...]
    outcome: Outcome


class Audit(NamedTuple):
    """The true values a random audit established for one applicant."""

    application_id: str
    truth: Mapping[Attribute, float]


class LearningResult(NamedTuple):
    params: Params
    diff: ParamsDiff


def next_version(version: str) -> str:
    """The name of the version after `version`: "v0" -> "v1"."""
    if not version.startswith("v") or not version[1:].isdecimal():
        raise ValueError(f"{version!r} is not a parameter version name")
    return f"v{int(version[1:]) + 1}"


def learn(
    prev_params: Params,
    shadow_records: Sequence[ShadowRecord],
    audits: Sequence[Audit],
    *,
    created_at: datetime,
    k: int | None = None,
    learn_reliabilities: bool = True,
    learn_calibration: bool = True,
) -> LearningResult:
    """The parameter version that follows `prev_params`, and what changed.

    `k` limits the step to the first k records and the audits among them (the learning
    curve). The two flags switch one half of the step off (the ablations): without
    `learn_reliabilities` the reliabilities are kept, without `learn_calibration` the
    calibration is.

    When no calibration can be fitted (fewer than 50 outcomes, or outcomes of one kind
    only) the parent's calibration is kept and the diff says why.
    """
    if k is not None and k < 0:
        raise ValueError("k must not be negative")
    records = list(shadow_records if k is None else shadow_records[:k])
    by_id = {record.application.application_id: record for record in records}
    if len(by_id) != len(records):
        raise ValueError("an application appears more than once among the outcomes")

    audit_ids = [audit.application_id for audit in audits]
    if len(set(audit_ids)) != len(audit_ids):
        raise ValueError("an application appears more than once among the audits")
    audited = [
        AuditedApplicant(by_id[audit.application_id].claims, audit.truth)
        for audit in audits
        if audit.application_id in by_id
    ]
    if not learn_reliabilities:
        audited = []

    tolerances = prev_params.policy_pack.tolerances
    counts = count_audit_results(audited, tolerances)
    reliabilities = update_reliabilities(prev_params.reliabilities, audited, tolerances)

    calibration = prev_params.calibration
    calibration_outcomes = 0
    note: str | None = "calibration was not part of this learning step"
    if learn_calibration:
        rescoring = prev_params.model_copy(update={"reliabilities": reliabilities})
        scored = [
            (raw_probability(record.application, record.claims, rescoring), record.outcome)
            for record in records
        ]
        usable = [(p_raw, outcome) for p_raw, outcome in scored if p_raw is not None]
        fitted = fit_calibration(
            [p_raw for p_raw, _ in usable],
            [outcome is Outcome.REPAID for _, outcome in usable],
        )
        if fitted.method == "identity":
            note = _why_not_fitted(usable)
        else:
            calibration, calibration_outcomes, note = fitted, fitted.n_samples, None

    version = next_version(prev_params.version)
    params = Params(
        version=version,
        parent_version=prev_params.version,
        created_at=created_at,
        reliabilities=reliabilities,
        risk_model=prev_params.risk_model,
        calibration=calibration,
        thresholds=prev_params.thresholds,
        policy_pack=prev_params.policy_pack,
    )
    diff = ParamsDiff(
        version=version,
        parent_version=prev_params.version,
        outcomes_used=len(records),
        audits_used=len(audited),
        reliabilities=tuple(
            _change(before, after, counts.get((before.source_type, before.attribute)))
            for before, after in zip(prev_params.reliabilities, reliabilities, strict=True)
        ),
        calibration_before=prev_params.calibration.method,
        calibration_after=calibration.method,
        calibration_outcomes=calibration_outcomes,
        calibration_note=note,
    )
    return LearningResult(params, diff)


def _why_not_fitted(usable: Sequence[tuple[float, Outcome]]) -> str:
    if len(usable) < MIN_OUTCOMES:
        return (
            f"{len(usable)} outcomes with a probability; at least {MIN_OUTCOMES} are needed "
            "to fit a calibration, so the parent's calibration is kept"
        )
    return "every outcome was the same, so the parent's calibration is kept"


def _change(before: Reliability, after: Reliability, count: AuditCount | None) -> ReliabilityChange:
    count = count or AuditCount()
    return ReliabilityChange(
        source_type=before.source_type,
        attribute=before.attribute,
        correct=count.correct,
        wrong=count.wrong,
        alpha_before=before.alpha,
        beta_before=before.beta,
        alpha_after=after.alpha,
        beta_after=after.beta,
        mean_before=before.mean,
        mean_after=after.mean,
    )
