"""The decision pipeline: the eleven pure stages wired into a LangGraph `StateGraph`.

    intake -> provenance -> graph -> conflicts -> resolve -> missing
           -> policy -> risk -> calibrate -> confidence -> decide

Each node reads the state and returns the values it adds. Nothing here reads the clock,
draws a random number, or touches a file, a database or the network, so the same
application, claims and parameters always give the same stages and the same decision hash.
Collecting evidence (stage 2) and storing the trace (stage 13) are I/O and happen in the
services, outside this graph.
"""

from collections.abc import Sequence
from functools import lru_cache
from typing import Any, TypedDict

from app.domain.base import DomainPack
from app.domain.registry import domain_pack_for
from app.engine.calibrate import calibrate
from app.engine.confidence import score_confidence
from app.engine.conflicts import detect_conflicts
from app.engine.decide import apply_decision_rule
from app.engine.graph import add_missing, add_policy, add_resolution, build_claim_graph
from app.engine.intake import run_intake
from app.engine.missing import find_missing
from app.engine.policy import evaluate_policy
from app.engine.provenance import tag_provenance
from app.engine.resolve import resolve_attributes, resolved_values
from app.engine.risk import score_risk
from app.models.application import Application
from app.models.canonical import canonical_hash, sha256_hex
from app.models.claim import Claim
from app.models.params import Params
from app.models.trace import (
    CalibrationResult,
    ClaimProvenance,
    ConflictRecord,
    Decision,
    DecisionTrace,
    DeterministicStages,
    EvidenceConfidence,
    EvidenceGraph,
    Explanation,
    IntakeResult,
    LLMCallRef,
    MissingItem,
    ResolvedAttribute,
    RiskResult,
    RuleResult,
    TraceStages,
)

TRACE_ID_HEX_DIGITS = 16


class PipelineState(TypedDict, total=False):
    """Inputs (set once at the boundary) and the output of each stage."""

    application: Application
    claims: tuple[Claim, ...]
    params: Params
    domain: DomainPack

    intake: IntakeResult
    provenance: tuple[ClaimProvenance, ...]
    graph: EvidenceGraph
    conflicts: tuple[ConflictRecord, ...]
    resolution: tuple[ResolvedAttribute, ...]
    missing: tuple[MissingItem, ...]
    features: dict[str, float]
    policy: tuple[RuleResult, ...]
    risk: RiskResult
    calibration: CalibrationResult
    evidence_confidence: EvidenceConfidence
    decision: Decision


def _intake(state: PipelineState) -> dict[str, Any]:
    return {"intake": run_intake(state["application"], state["domain"])}


def _provenance(state: PipelineState) -> dict[str, Any]:
    as_of = state["application"].as_of
    return {"provenance": tag_provenance(state["claims"], state["params"], as_of)}


def _graph(state: PipelineState) -> dict[str, Any]:
    return {"graph": build_claim_graph(state["claims"], state["domain"])}


def _conflicts(state: PipelineState) -> dict[str, Any]:
    return {"conflicts": detect_conflicts(state["claims"], state["graph"], state["domain"])}


def _resolve(state: PipelineState) -> dict[str, Any]:
    resolution, conflicts = resolve_attributes(
        state["claims"],
        state["provenance"],
        state["graph"],
        state["conflicts"],
        state["params"].thresholds,
    )
    return {
        "resolution": resolution,
        "conflicts": conflicts,
        "graph": add_resolution(state["graph"], resolution),
    }


def _missing(state: PipelineState) -> dict[str, Any]:
    missing = find_missing(state["claims"], state["domain"])
    return {"missing": missing, "graph": add_missing(state["graph"], missing)}


def _policy(state: PipelineState) -> dict[str, Any]:
    domain = state["domain"]
    features = domain.features(state["application"], resolved_values(state["resolution"]))
    policy = evaluate_policy(features, domain.policy.rules)
    return {
        "features": features,
        "policy": policy,
        "graph": add_policy(state["graph"], policy, domain),
    }


def _risk(state: PipelineState) -> dict[str, Any]:
    return {"risk": score_risk(state["params"].risk_model, state["features"])}


def _calibrate(state: PipelineState) -> dict[str, Any]:
    return {"calibration": calibrate(state["risk"].p_raw, state["params"].calibration)}


def _confidence(state: PipelineState) -> dict[str, Any]:
    config = state["domain"].policy.confidence
    return {
        "evidence_confidence": score_confidence(
            state["resolution"], state["conflicts"], state["missing"], config
        )
    }


def _decide(state: PipelineState) -> dict[str, Any]:
    return {
        "decision": apply_decision_rule(
            state["policy"],
            state["calibration"],
            state["evidence_confidence"],
            state["conflicts"],
            state["params"].thresholds,
        )
    }


# Stage numbers follow the specification; 2 (evidence collection) is outside the graph.
STAGES = (
    ("stage_01_intake", _intake),
    ("stage_03_provenance", _provenance),
    ("stage_04_graph", _graph),
    ("stage_05_conflicts", _conflicts),
    ("stage_06_resolve", _resolve),
    ("stage_07_missing", _missing),
    ("stage_08_policy", _policy),
    ("stage_09_risk", _risk),
    ("stage_10_calibrate", _calibrate),
    ("stage_11_confidence", _confidence),
    ("stage_12_decide", _decide),
)


@lru_cache(maxsize=1)
def _compiled_graph() -> Any:
    """The compiled graph. Built once: it holds no state between runs."""
    # Imported here, not at the top: LangGraph takes seconds to import, and commands
    # that never decide (verifying the chain, listing decisions) should not pay for it.
    from langgraph.graph import END, START, StateGraph

    builder = StateGraph(PipelineState)
    previous = START
    for name, node in STAGES:
        builder.add_node(name, node)
        builder.add_edge(previous, name)
        previous = name
    builder.add_edge(previous, END)
    return builder.compile()


def run_pipeline(
    application: Application, claims: Sequence[Claim], params: Params
) -> DeterministicStages:
    """Run stages 1 to 12 and return their outputs.

    The claims must all belong to `application` and have distinct ids (one claim per
    source and attribute); anything else is a caller error and raises `ValueError`.
    """
    claims = tuple(claims)
    foreign = [claim.id for claim in claims if claim.application_id != application.application_id]
    if foreign:
        raise ValueError(
            f"claims {foreign} do not belong to application {application.application_id!r}"
        )
    ids = [claim.id for claim in claims]
    if len(set(ids)) != len(ids):
        raise ValueError("two claims have the same id: a source may state an attribute only once")

    initial: PipelineState = {
        "application": application,
        "claims": claims,
        "params": params,
        "domain": domain_pack_for(params.policy_pack),
    }
    state = _compiled_graph().invoke(initial)
    return DeterministicStages(
        intake=state["intake"],
        evidence=claims,
        provenance=state["provenance"],
        graph=state["graph"],
        conflicts=state["conflicts"],
        resolution=state["resolution"],
        missing=state["missing"],
        policy=state["policy"],
        risk=state["risk"],
        calibration=state["calibration"],
        evidence_confidence=state["evidence_confidence"],
        decision=state["decision"],
    )


def trace_id_for(application_id: str, params_version: str) -> str:
    """Deterministic trace id: one decision per application and parameter version."""
    digest = sha256_hex(f"{application_id}|{params_version}")
    return f"trc_{digest[:TRACE_ID_HEX_DIGITS]}"


def compute_decision_hash(stages: DeterministicStages) -> str:
    """SHA-256 of the canonical JSON of the deterministic stages, intake to decision.

    `llm_calls` and `explanation` are left out even when `stages` is a full `TraceStages`,
    so rewording an explanation does not change the hash.
    """
    deterministic = stages.model_dump(mode="json", include=set(DeterministicStages.model_fields))
    return canonical_hash(deterministic)


def assemble_trace(
    application: Application,
    params: Params,
    stages: DeterministicStages,
    explanation: Explanation,
    llm_calls: Sequence[LLMCallRef] = (),
) -> DecisionTrace:
    """Put the stages, the explanation and the identifiers together into a trace."""
    return DecisionTrace(
        trace_id=trace_id_for(application.application_id, params.version),
        application_id=application.application_id,
        params_version=params.version,
        stages=TraceStages(
            **{name: getattr(stages, name) for name in DeterministicStages.model_fields},
            llm_calls=tuple(llm_calls),
            explanation=explanation,
        ),
        decision_hash=compute_decision_hash(stages),
    )
