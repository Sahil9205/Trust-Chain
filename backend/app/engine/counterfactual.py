"""Counterfactuals: the smallest change that would flip a stored decision's label.

Pure: same trace and params always give the same scenarios. Nothing is written to the
audit log or the evidence of the stored trace. Hypothetical levers (missing verification
treated as present, conflict resolved the other way) are marked `hypothetical=true`.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.base import DomainPack
from app.domain.registry import domain_pack_for
from app.engine.calibrate import calibrate
from app.engine.confidence import score_confidence
from app.engine.decide import apply_decision_rule
from app.engine.intake import run_intake
from app.engine.pipeline import run_pipeline
from app.engine.policy import evaluate_policy
from app.engine.resolve import resolved_values
from app.engine.risk import score_risk
from app.models.application import MAX_TENOR_MONTHS, Application
from app.models.claim import Attribute, Claim
from app.models.params import Params
from app.models.trace import (
    DecisionLabel,
    DecisionTrace,
    DeterministicStages,
    EvidenceGraph,
    MissingItem,
    Probability,
    ResolvedAttribute,
)

ALLOWED_TENORS: tuple[int, ...] = (12, 24, 36, 48, 60)
AMOUNT_CUTS: tuple[float, ...] = (0.10, 0.20, 0.30, 0.40, 0.50)


class LeverKind(StrEnum):
    ACTUAL = "actual"
    HYPOTHETICAL = "hypothetical"


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lever: str
    kind: LeverKind
    # Human-readable before/after for the lever (amount, tenor, tenure, …).
    value_from: float | int | str
    value_to: float | int | str
    new_decision: DecisionLabel
    new_p_cal: Probability | None
    delta_p: float | None
    # True when the scenario assumes evidence the stored file does not have.
    hypothetical: bool
    # Absolute relative size of the change, for ranking among flips of the same kind.
    relative_change: float = Field(ge=0)


class CounterfactualResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    original_label: DecisionLabel
    original_p_cal: Probability | None
    scenarios: tuple[Scenario, ...]
    # True when at least one scenario changes the label.
    flipped: bool
    # When nothing flips, the scenario with the largest |delta_p|, else None.
    best_delta: Scenario | None = None


def find_counterfactuals(trace: DecisionTrace, params: Params) -> CounterfactualResult:
    """Search the fixed lever list and return ranked scenarios for `trace` under `params`."""
    if params.version != trace.params_version:
        raise ValueError(
            f"trace {trace.trace_id} was decided under params {trace.params_version}, "
            f"not {params.version}"
        )

    application = _application_from_trace(trace)
    claims = trace.stages.evidence
    domain = domain_pack_for(params.policy_pack)
    original_label = trace.stages.decision.label
    original_p = trace.stages.calibration.p_cal

    found: list[Scenario] = []
    found.extend(_amount_scenarios(application, claims, params, original_label, original_p))
    found.extend(_tenor_scenarios(application, claims, params, original_label, original_p))
    found.extend(
        _tenure_verified_scenarios(application, claims, params, domain, trace.stages, original_p)
    )
    found.extend(
        _income_verified_scenarios(application, claims, params, domain, trace.stages, original_p)
    )
    found.extend(
        _conflict_swap_scenarios(application, claims, params, domain, trace.stages, original_p)
    )

    draft = CounterfactualResult(
        original_label=original_label,
        original_p_cal=original_p,
        scenarios=tuple(found),
        flipped=False,
        best_delta=None,
    )
    ranked = rank_for_display(draft)
    flips = [scenario for scenario in ranked if scenario.new_decision is not original_label]
    best_delta = None
    if not flips and ranked:
        best_delta = max(
            ranked,
            key=lambda scenario: abs(scenario.delta_p) if scenario.delta_p is not None else -1.0,
        )
    return CounterfactualResult(
        original_label=original_label,
        original_p_cal=original_p,
        scenarios=ranked,
        flipped=bool(flips),
        best_delta=best_delta,
    )


def _amount_scenarios(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    original_label: DecisionLabel,
    original_p: float | None,
) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for cut in AMOUNT_CUTS:
        new_amount = round(application.requested_amount * (1.0 - cut), 2)
        if new_amount <= 0:
            continue
        changed = application.model_copy(update={"requested_amount": new_amount})
        stages = run_pipeline(changed, claims, params, use_graph=False)
        scenarios.append(
            _scenario(
                lever="reduce_requested_amount",
                kind=LeverKind.ACTUAL,
                value_from=application.requested_amount,
                value_to=new_amount,
                stages=stages,
                original_p=original_p,
                relative_change=cut,
                hypothetical=False,
            )
        )
        if stages.decision.label is not original_label:
            break
    return scenarios


def _tenor_scenarios(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    original_label: DecisionLabel,
    original_p: float | None,
) -> list[Scenario]:
    scenarios: list[Scenario] = []
    longer = [
        tenor for tenor in ALLOWED_TENORS if application.tenor_months < tenor <= MAX_TENOR_MONTHS
    ]
    for tenor in longer:
        changed = application.model_copy(update={"tenor_months": tenor})
        stages = run_pipeline(changed, claims, params, use_graph=False)
        relative = (tenor - application.tenor_months) / max(application.tenor_months, 1)
        scenarios.append(
            _scenario(
                lever="extend_tenor",
                kind=LeverKind.ACTUAL,
                value_from=application.tenor_months,
                value_to=tenor,
                stages=stages,
                original_p=original_p,
                relative_change=relative,
                hypothetical=False,
            )
        )
        if stages.decision.label is not original_label:
            break
    return scenarios


def _tenure_verified_scenarios(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    domain: DomainPack,
    stages: DeterministicStages,
    original_p: float | None,
) -> list[Scenario]:
    soft = next(
        (rule for rule in domain.policy.rules if rule.feature == "tenure_months"),
        None,
    )
    if soft is None:
        return []
    threshold = soft.threshold
    current = next(
        (item for item in stages.resolution if item.attribute is Attribute.TENURE_MONTHS),
        None,
    )
    if current is None:
        return []
    # Already at or above the soft threshold and tenure verification present: nothing to try.
    tenure_missing = any(item.attribute is Attribute.TENURE_MONTHS for item in stages.missing)
    if current.value >= threshold and not tenure_missing:
        return []

    patched_resolution = tuple(
        item.model_copy(update={"value": threshold})
        if item.attribute is Attribute.TENURE_MONTHS
        else item
        for item in stages.resolution
    )
    patched_missing = tuple(
        item for item in stages.missing if item.attribute is not Attribute.TENURE_MONTHS
    )
    new_stages = _decide_from_resolution(
        application, params, domain, patched_resolution, stages.conflicts, patched_missing
    )
    return [
        _scenario(
            lever="tenure_verified_at_threshold",
            kind=LeverKind.HYPOTHETICAL,
            value_from=current.value,
            value_to=threshold,
            stages=new_stages,
            original_p=original_p,
            relative_change=abs(threshold - current.value) / max(abs(current.value), 1.0),
            hypothetical=True,
        )
    ]


def _income_verified_scenarios(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    domain: DomainPack,
    stages: DeterministicStages,
    original_p: float | None,
) -> list[Scenario]:
    income_missing = [item for item in stages.missing if item.attribute is Attribute.MONTHLY_INCOME]
    if not income_missing:
        return []
    patched_missing = tuple(
        item for item in stages.missing if item.attribute is not Attribute.MONTHLY_INCOME
    )
    new_stages = _decide_from_resolution(
        application, params, domain, stages.resolution, stages.conflicts, patched_missing
    )
    return [
        _scenario(
            lever="income_verification_present",
            kind=LeverKind.HYPOTHETICAL,
            value_from="missing",
            value_to="present",
            stages=new_stages,
            original_p=original_p,
            relative_change=income_missing[0].confidence_penalty,
            hypothetical=True,
        )
    ]


def _conflict_swap_scenarios(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    domain: DomainPack,
    stages: DeterministicStages,
    original_p: float | None,
) -> list[Scenario]:
    scenarios: list[Scenario] = []
    by_id = {claim.id: claim for claim in claims}
    for conflict in stages.conflicts:
        if conflict.attribute not in {
            Attribute.MONTHLY_INCOME,
            Attribute.TENURE_MONTHS,
            Attribute.BUREAU_SCORE,
            Attribute.EXISTING_EMI,
        }:
            continue
        winner = next(
            (item for item in stages.resolution if item.attribute is conflict.attribute),
            None,
        )
        if winner is None or conflict.resolved_to is None:
            continue
        # Prefer a claim in the conflict list that is not the winner; else any other claim.
        candidates = [
            claim_id
            for claim_id in conflict.claim_ids
            if claim_id != winner.resolved_from_claim_id and claim_id in by_id
        ]
        if not candidates:
            others = [
                claim
                for claim in claims
                if claim.attribute is conflict.attribute
                and claim.id != winner.resolved_from_claim_id
            ]
            if not others:
                continue
            runner = others[0]
        else:
            runner = by_id[candidates[0]]
        if runner.is_text:
            continue
        patched_resolution = tuple(
            item.model_copy(
                update={
                    "value": runner.numeric_value,
                    "resolved_from_claim_id": runner.id,
                    "source_type": runner.source_type,
                }
            )
            if item.attribute is conflict.attribute
            else item
            for item in stages.resolution
        )
        new_stages = _decide_from_resolution(
            application, params, domain, patched_resolution, stages.conflicts, stages.missing
        )
        relative = abs(runner.numeric_value - winner.value) / max(abs(winner.value), 1.0)
        scenarios.append(
            _scenario(
                lever=f"conflict_resolved_other_way:{conflict.attribute.value}",
                kind=LeverKind.HYPOTHETICAL,
                value_from=winner.value,
                value_to=runner.numeric_value,
                stages=new_stages,
                original_p=original_p,
                relative_change=relative,
                hypothetical=True,
            )
        )
    return scenarios


def _decide_from_resolution(
    application: Application,
    params: Params,
    domain: DomainPack,
    resolution: Sequence[ResolvedAttribute],
    conflicts: Sequence[Any],
    missing: Sequence[MissingItem],
) -> DeterministicStages:
    """Re-run intake EMI, then policy → risk → calibrate → confidence → decide (D15)."""
    intake = run_intake(application, domain)
    features = domain.features(application, resolved_values(resolution))
    policy = evaluate_policy(features, domain.policy.rules)
    risk = score_risk(params.risk_model, features)
    calibration = calibrate(risk.p_raw, params.calibration)
    evidence_confidence = score_confidence(resolution, conflicts, missing, domain.policy.confidence)
    decision = apply_decision_rule(
        policy, calibration, evidence_confidence, conflicts, params.thresholds
    )
    return DeterministicStages(
        intake=intake,
        evidence=(),
        provenance=(),
        graph=EvidenceGraph(nodes=(), edges=()),
        conflicts=tuple(conflicts),
        resolution=tuple(resolution),
        missing=tuple(missing),
        policy=policy,
        risk=risk,
        calibration=calibration,
        evidence_confidence=evidence_confidence,
        decision=decision,
    )


def _scenario(
    *,
    lever: str,
    kind: LeverKind,
    value_from: float | int | str,
    value_to: float | int | str,
    stages: DeterministicStages,
    original_p: float | None,
    relative_change: float,
    hypothetical: bool,
) -> Scenario:
    new_p = stages.calibration.p_cal
    delta = None if original_p is None or new_p is None else new_p - original_p
    return Scenario(
        lever=lever,
        kind=kind,
        value_from=value_from,
        value_to=value_to,
        new_decision=stages.decision.label,
        new_p_cal=new_p,
        delta_p=delta,
        hypothetical=hypothetical,
        relative_change=relative_change,
    )


def _application_from_trace(trace: DecisionTrace) -> Application:
    intake = trace.stages.intake
    return Application(
        application_id=trace.application_id,
        requested_amount=intake.requested_amount,
        tenor_months=intake.tenor_months,
        annual_rate=intake.annual_rate,
        as_of=intake.as_of,
    )


def rank_for_display(
    result: CounterfactualResult,
) -> tuple[Scenario, ...]:
    """Label-flipping scenarios first, then the rest in engine search order ranking."""
    flips = [s for s in result.scenarios if s.new_decision is not result.original_label]
    rest = [s for s in result.scenarios if s.new_decision is result.original_label]
    flips_sorted = sorted(
        flips,
        key=lambda s: (0 if s.kind is LeverKind.ACTUAL else 1, s.relative_change),
    )
    rest_sorted = sorted(
        rest,
        key=lambda s: (0 if s.kind is LeverKind.ACTUAL else 1, s.relative_change),
    )
    return tuple(flips_sorted + rest_sorted)
