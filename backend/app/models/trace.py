"""The decision trace: the machine-readable record of one decision, stage by stage.

`DeterministicStages` holds what the pure engine computes (stages 1 to 12). Its canonical
hash is the trace's `decision_hash`, which is what a replay compares. `TraceStages` adds the
two parts that involve a language model (`llm_calls`, `explanation`); they are outside the
hash, so a reworded explanation never looks like a changed decision.

Every field is described in docs/TRACE_SCHEMA.md.
"""

from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.models.claim import Attribute, Claim, SourceType
from app.models.evidence import EvidenceEdge
from app.models.policy import Comparison, Thresholds, ToleranceKind

SCHEMA_VERSION = "1.0"

Probability = Annotated[float, Field(ge=0, le=1)]


class _TraceModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Stage 1: intake ---------------------------------------------------------


class IntakeResult(_TraceModel):
    """The application terms the decision was made on, and the instalment they imply."""

    requested_amount: float
    tenor_months: int
    annual_rate: float
    as_of: AwareDatetime
    new_emi: float = Field(gt=0)


# --- Stage 3: provenance -----------------------------------------------------


class ClaimProvenance(_TraceModel):
    """How much one claim is trusted under the parameter version in force."""

    claim_id: str
    source_type: SourceType
    attribute: Attribute
    # Mean of the source's Beta distribution, before any recency decay.
    base_reliability: Probability
    age_days: float = Field(ge=0)
    recency_factor: float = Field(gt=0, le=1)
    # base_reliability * recency_factor: the number resolution and confidence use.
    effective_reliability: Probability
    # 95% credible interval of the reliability, scaled by the same recency factor.
    reliability_ci: tuple[float, float]


# --- Stage 4: evidence graph -------------------------------------------------


class NodeKind(StrEnum):
    CLAIM = "claim"
    RESOLVED = "resolved"
    RULE = "rule"
    MISSING = "missing"


class GraphNode(_TraceModel):
    # claim: the claim id. resolved: "res_<attribute>". rule: "rule_<rule id>".
    # missing: "missing_<required verification id>".
    id: str
    kind: NodeKind
    attribute: Attribute | None = None
    label: str


class EvidenceGraph(_TraceModel):
    nodes: tuple[GraphNode, ...]
    edges: tuple[EvidenceEdge, ...]


# --- Stages 5 and 6: conflicts and resolution --------------------------------


class Detector(StrEnum):
    NUMERIC = "numeric"
    NLI = "nli"


class ConflictRecord(_TraceModel):
    """An attribute on which at least two claims contradict each other."""

    attribute: Attribute
    # The claims that take part in a contradiction, in evidence order.
    claim_ids: tuple[str, ...] = Field(min_length=2)
    detector: Detector
    # The largest difference between two contradicting claims, in the tolerance's own terms
    # (a fraction for a relative tolerance, the attribute's unit for an absolute one).
    difference: float = Field(ge=0)
    difference_kind: ToleranceKind
    tolerance: float
    # Filled in by resolution (stage 6). `resolved_to` is the most reliable claim on the
    # attribute. It need not be one of `claim_ids`: it may agree with every other claim
    # while two less reliable ones contradict each other.
    resolved_to: str | None = None
    margin: float | None = None
    ambiguous: bool = False


class ResolutionMethod(StrEnum):
    SINGLE_SOURCE = "single_source"
    AGREEING_SOURCES = "agreeing_sources"
    HIGHEST_RELIABILITY = "highest_reliability"


class ResolvedAttribute(_TraceModel):
    """The one value the engine settled on for an attribute, and where it came from."""

    attribute: Attribute
    value: float
    resolved_from_claim_id: str
    source_type: SourceType
    effective_reliability: Probability
    method: ResolutionMethod
    # Winner's effective reliability minus the runner-up's. None with a single claim.
    margin: float | None = None


# --- Stage 7: missing verification -------------------------------------------


class MissingItem(_TraceModel):
    """A verification the policy pack expects and no source supplied."""

    id: str
    attribute: Attribute
    expected_sources: tuple[SourceType, ...]
    why_it_matters: str
    confidence_penalty: Probability


# --- Stage 8: policy ---------------------------------------------------------


class RuleStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    # The rule's input has no resolved value, so the rule could not be evaluated.
    NA = "na"


class RuleResult(_TraceModel):
    rule_id: str
    description: str
    feature: str
    op: Comparison
    threshold: float
    hard: bool
    status: RuleStatus
    value: float | None = None


# --- Stages 9 to 11: risk, calibration, evidence confidence ------------------


class RiskResult(_TraceModel):
    features: dict[str, float]
    # P(repay) from the risk model. None when a feature it needs could not be computed.
    p_raw: Probability | None


class CalibrationResult(_TraceModel):
    p_cal: Probability | None
    ci_lo: Probability | None
    ci_hi: Probability | None
    # Outcomes behind the interval. 0 means no outcome evidence yet (identity calibration).
    bin_n: int = Field(ge=0)


class ConfidenceComponents(_TraceModel):
    """score = clip(coverage_weighted_reliability - the three penalties, 0, 1)"""

    # Per attribute: weight * effective reliability of the resolved claim (0 with no claim).
    coverage: dict[Attribute, float]
    coverage_weighted_reliability: float
    conflict_penalty: float
    ambiguity_penalty: float
    missing_penalty: float


class EvidenceConfidence(_TraceModel):
    """How complete and trustworthy the evidence is. Not a probability of repayment."""

    score: Probability
    components: ConfidenceComponents


# --- Stage 12: decision ------------------------------------------------------


class DecisionLabel(StrEnum):
    APPROVE = "APPROVE"
    REFER_TO_HUMAN = "REFER_TO_HUMAN"
    REJECT = "REJECT"


class ReasonCode(StrEnum):
    POLICY_HARD_FAIL = "POLICY_HARD_FAIL"
    LOW_REPAYMENT_PROBABILITY = "LOW_REPAYMENT_PROBABILITY"
    POLICY_SOFT_FAIL = "POLICY_SOFT_FAIL"
    POLICY_NOT_EVALUABLE = "POLICY_NOT_EVALUABLE"
    RISK_NOT_COMPUTABLE = "RISK_NOT_COMPUTABLE"
    AMBIGUOUS_EVIDENCE = "AMBIGUOUS_EVIDENCE"
    LOW_EVIDENCE_CONFIDENCE = "LOW_EVIDENCE_CONFIDENCE"
    PROBABILITY_BELOW_APPROVAL = "PROBABILITY_BELOW_APPROVAL"
    ALL_CONDITIONS_MET = "ALL_CONDITIONS_MET"


class Reason(_TraceModel):
    code: ReasonCode
    text: str
    # The trace fields the reason rests on, for example "policy.tenure_months".
    refs: tuple[str, ...] = Field(min_length=1)


class Decision(_TraceModel):
    label: DecisionLabel
    reasons: tuple[Reason, ...] = Field(min_length=1)
    thresholds: Thresholds


# --- Outside the deterministic part ------------------------------------------


class LLMCallRef(_TraceModel):
    """A cached language-model call the decision used. The response hash lets a replay
    detect a cache entry that was changed afterwards."""

    cache_id: str
    purpose: str
    response_hash: str


class Explanation(_TraceModel):
    text: str
    # True when every number and claim id in the text was checked against the trace.
    validated: bool


class Integrity(_TraceModel):
    """Position of the decision in the audit chain. Attached when a stored trace is read;
    it cannot be part of the stored payload, because the hash covers that payload."""

    seq: int = Field(ge=1)
    prev_hash: str
    hash: str


# --- The trace ---------------------------------------------------------------


class DeterministicStages(_TraceModel):
    intake: IntakeResult
    evidence: tuple[Claim, ...]
    provenance: tuple[ClaimProvenance, ...]
    graph: EvidenceGraph
    conflicts: tuple[ConflictRecord, ...]
    resolution: tuple[ResolvedAttribute, ...]
    missing: tuple[MissingItem, ...]
    policy: tuple[RuleResult, ...]
    risk: RiskResult
    calibration: CalibrationResult
    evidence_confidence: EvidenceConfidence
    decision: Decision


class TraceStages(DeterministicStages):
    llm_calls: tuple[LLMCallRef, ...] = ()
    explanation: Explanation


class DecisionTrace(_TraceModel):
    trace_id: str = Field(pattern=r"^trc_[0-9a-f]{16}$")
    schema_version: str = SCHEMA_VERSION
    application_id: str
    params_version: str
    stages: TraceStages
    # SHA-256 of the canonical JSON of the deterministic stages (intake to decision).
    decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    integrity: Integrity | None = None


# --- Views of a stored trace ---------------------------------------------------


class DecisionSummary(_TraceModel):
    """One row of the decisions list: what is needed to find and filter decisions without
    loading every trace. Derived from a stored trace, never a source of truth."""

    trace_id: str
    # Position of the DECISION_MADE event in the audit log.
    seq: int = Field(ge=1)
    application_id: str
    params_version: str
    label: DecisionLabel
    p_cal: Probability | None
    confidence: Probability
    conflicts: int = Field(ge=0)
    ambiguous: bool
    missing: int = Field(ge=0)
    # When the decision was recorded (the audit event's timestamp).
    created_at: AwareDatetime

    @classmethod
    def from_trace(cls, trace: DecisionTrace, seq: int, created_at: AwareDatetime) -> Self:
        stages = trace.stages
        return cls(
            trace_id=trace.trace_id,
            seq=seq,
            application_id=trace.application_id,
            params_version=trace.params_version,
            label=stages.decision.label,
            p_cal=stages.calibration.p_cal,
            confidence=stages.evidence_confidence.score,
            conflicts=len(stages.conflicts),
            ambiguous=any(conflict.ambiguous for conflict in stages.conflicts),
            missing=len(stages.missing),
            created_at=created_at,
        )


class ReplayDifference(_TraceModel):
    """One value that differs between a stored decision and its replay."""

    # The stage the value belongs to, for example "risk".
    stage: str
    # Where in the stages, for example "risk.p_raw" or "conflicts[0].margin".
    path: str
    # The two values as JSON data. None when one side does not have the field.
    stored: Any
    replayed: Any


class ReplayResult(_TraceModel):
    """The outcome of recomputing a stored decision from its recorded inputs."""

    trace_id: str
    params_version: str
    # True when the recomputed stages are the same as the stored ones.
    match: bool
    stored_hash: str
    replayed_hash: str
    diff: tuple[ReplayDifference, ...] = ()
