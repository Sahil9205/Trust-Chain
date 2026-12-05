import hashlib

import pytest

from app.engine.pipeline import (
    assemble_trace,
    compute_decision_hash,
    raw_probability,
    run_pipeline,
    trace_id_for,
)
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.models.evidence import EdgeType, EvidenceEdge
from app.models.params import Params
from app.models.trace import (
    DecisionLabel,
    DecisionTrace,
    Detector,
    Explanation,
    NodeKind,
    ReasonCode,
    ResolutionMethod,
    RuleStatus,
)
from app.sim.cohorts import COHORTS, build_cohort
from tests.conftest import make_claim

Rohan = tuple[Application, tuple[Claim, ...]]


def _claim(claims: tuple[Claim, ...], source_type: SourceType, attribute: Attribute) -> Claim:
    return next(
        claim
        for claim in claims
        if claim.source_type is source_type and claim.attribute is attribute
    )


def test_rohan(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    form_tenure = _claim(claims, SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS)
    employer_tenure = _claim(claims, SourceType.EMPLOYER_VERIFICATION, Attribute.TENURE_MONTHS)

    stages = run_pipeline(application, claims, params_v0)

    # 200,000 over 36 months at 14%: r = 0.0116667, (1 + r)^36 = 1.51827,
    # EMI = 200000 * r * 1.51827 / 0.51827 = 6,835.5
    assert stages.intake.new_emi == pytest.approx(6_835.5, abs=1)

    # The only conflict is on tenure (36 against 8 months), found by the numeric detector.
    (conflict,) = stages.conflicts
    assert conflict.attribute is Attribute.TENURE_MONTHS
    assert conflict.detector is Detector.NUMERIC
    assert conflict.claim_ids == (form_tenure.id, employer_tenure.id)
    # It resolves to the employer: 0.85 against 0.60, margin 0.25, well above 0.10.
    assert conflict.resolved_to == employer_tenure.id
    assert conflict.margin == pytest.approx(0.25)
    assert not conflict.ambiguous

    resolution = {item.attribute: item for item in stages.resolution}
    assert resolution[Attribute.TENURE_MONTHS].value == 8
    assert resolution[Attribute.TENURE_MONTHS].method is ResolutionMethod.HIGHEST_RELIABILITY
    assert resolution[Attribute.MONTHLY_INCOME].value == 80_500  # the slip, not the form
    assert resolution[Attribute.MONTHLY_INCOME].method is ResolutionMethod.AGREEING_SOURCES
    assert resolution[Attribute.EXISTING_EMI].value == 5_100  # the bureau, not the form
    assert resolution[Attribute.BUREAU_SCORE].method is ResolutionMethod.SINGLE_SOURCE

    # Slip, employer check and bureau report are all there.
    assert stages.missing == ()

    # 0.35 * 0.90 + 0.15 * 0.85 + 0.30 * 0.90 + 0.20 * 0.90 = 0.8925, minus one conflict.
    components = stages.evidence_confidence.components
    assert components.coverage_weighted_reliability == pytest.approx(0.8925)
    assert components.conflict_penalty == pytest.approx(0.05)
    assert (components.ambiguity_penalty, components.missing_penalty) == (0, 0)
    assert stages.evidence_confidence.score == pytest.approx(0.8425)

    # Features come from the resolved values:
    # (5,100 + 6,835.5) / 80,500 = 0.1483 and 200,000 / 80,500 = 2.4845.
    assert stages.risk.features == pytest.approx(
        {
            "total_emi_ratio": 0.1483,
            "bureau_score": 760,
            "tenure_months": 8,
            "loan_to_income": 2.4845,
        },
        abs=1e-4,
    )
    policy = {result.rule_id: result for result in stages.policy}
    assert policy["tenure_months"].status is RuleStatus.FAIL
    assert not policy["tenure_months"].hard
    assert {policy[rule].status for rule in ("emi_ratio", "bureau_score", "loan_to_income")} == {
        RuleStatus.PASS
    }

    # logit = 2.0 + 1.5173 + 1.2 - 0.1867 + 0.0758 = 4.6064, so P(repay) = 0.990.
    assert stages.risk.p_raw == pytest.approx(0.990, abs=1e-3)
    assert stages.calibration.p_cal == stages.risk.p_raw

    # A very likely repayer on good evidence is still not approved: the tenure rule failed.
    assert stages.decision.label is DecisionLabel.REFER_TO_HUMAN
    assert [reason.code for reason in stages.decision.reasons] == [ReasonCode.POLICY_SOFT_FAIL]
    assert stages.decision.reasons[0].refs == ("policy.tenure_months",)


def test_losing_claims_are_kept(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    form_tenure = _claim(claims, SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS)
    employer_tenure = _claim(claims, SourceType.EMPLOYER_VERIFICATION, Attribute.TENURE_MONTHS)

    stages = run_pipeline(application, claims, params_v0)

    # Every claim is in the evidence, has a provenance record and a graph node, in order.
    assert stages.evidence == claims
    assert [record.claim_id for record in stages.provenance] == [claim.id for claim in claims]
    claim_nodes = [node.id for node in stages.graph.nodes if node.kind is NodeKind.CLAIM]
    assert claim_nodes == [claim.id for claim in claims]
    # The claim that lost is still there, with the contradiction that set it aside.
    assert form_tenure in stages.evidence
    assert (
        EvidenceEdge(src_id=form_tenure.id, dst_id=employer_tenure.id, type=EdgeType.CONTRADICTS)
        in stages.graph.edges
    )


def test_graph_connects_evidence_to_the_policy_outcome(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    employer_tenure = _claim(claims, SourceType.EMPLOYER_VERIFICATION, Attribute.TENURE_MONTHS)

    graph = run_pipeline(application, claims, params_v0).graph

    # The path an auditor follows: employer claim <- resolved tenure -> violated rule.
    assert (
        EvidenceEdge(
            src_id="res_tenure_months", dst_id=employer_tenure.id, type=EdgeType.DERIVED_FROM
        )
        in graph.edges
    )
    assert (
        EvidenceEdge(
            src_id="res_tenure_months", dst_id="rule_tenure_months", type=EdgeType.VIOLATES
        )
        in graph.edges
    )
    # No edge points at a node that does not exist.
    node_ids = {node.id for node in graph.nodes}
    assert len(node_ids) == len(graph.nodes)
    assert all(edge.src_id in node_ids and edge.dst_id in node_ids for edge in graph.edges)


def test_pipeline_is_pure(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    before = (application.model_dump_json(), [claim.model_dump_json() for claim in claims])
    params_before = params_v0.model_dump_json()

    first = run_pipeline(application, claims, params_v0)
    second = run_pipeline(application, claims, params_v0)

    assert first == second
    assert compute_decision_hash(first) == compute_decision_hash(second)
    # The inputs are exactly as they were.
    assert (application.model_dump_json(), [c.model_dump_json() for c in claims]) == before
    assert params_v0.model_dump_json() == params_before


def test_pipeline_20_applicants(trained_params: Params) -> None:
    records = build_cohort(COHORTS["H"], size=20)

    for record in records:
        stages = run_pipeline(record.application, record.claims, trained_params)
        trace = assemble_trace(
            record.application,
            trained_params,
            stages,
            Explanation(text="not under test", validated=True),
        )

        # The trace is valid against its own schema after a trip through JSON.
        assert DecisionTrace.model_validate_json(trace.model_dump_json()) == trace
        # Every resolved value is traceable to a claim that is in the evidence.
        evidence_ids = {claim.id for claim in stages.evidence}
        assert {item.resolved_from_claim_id for item in stages.resolution} <= evidence_ids
        # Every conflict names the claim its attribute was resolved to.
        resolved_to = {item.attribute: item.resolved_from_claim_id for item in stages.resolution}
        assert all(
            conflict.resolved_to == resolved_to[conflict.attribute] for conflict in stages.conflicts
        )
        # Calibration is the identity in version 0.
        assert stages.calibration.p_cal == stages.risk.p_raw
        # The label follows from the recorded facts: a HARD failure always rejects.
        hard_fail = any(rule.hard and rule.status is RuleStatus.FAIL for rule in stages.policy)
        if hard_fail:
            assert stages.decision.label is DecisionLabel.REJECT


def test_plain_runner_gives_the_same_stages_as_the_graph(trained_params: Params) -> None:
    # The evaluation scores thousands of applicants with the plain runner. Its numbers
    # are only worth reporting if it decides exactly as the graph the product uses.
    for record in build_cohort(COHORTS["H"], size=20):
        plain = run_pipeline(record.application, record.claims, trained_params, use_graph=False)
        graph = run_pipeline(record.application, record.claims, trained_params)

        assert plain == graph
        assert compute_decision_hash(plain) == compute_decision_hash(graph)


def test_raw_probability_is_the_risk_stage_of_the_full_decision(
    rohan: Rohan, params_v0: Params
) -> None:
    application, claims = rohan

    # The same hand-computed value as in test_rohan: logit 4.6064.
    assert raw_probability(application, claims, params_v0) == pytest.approx(0.990, abs=1e-3)
    assert (
        raw_probability(application, claims, params_v0)
        == run_pipeline(application, claims, params_v0).risk.p_raw
    )
    # Without evidence there is no probability, and none is invented.
    assert raw_probability(application, (), params_v0) is None


def test_raw_probability_follows_the_reliabilities_it_is_given(
    rohan: Rohan, params_v0: Params
) -> None:
    # The learning step re-scores applicants under updated reliabilities. Here the form
    # is trusted above the employer, so tenure resolves to 36 months instead of 8:
    # the logit rises by 0.2 * 28 / 30 = 0.1867, to 4.7931.
    application, claims = rohan
    form_first = tuple(
        item.model_copy(update={"alpha": 99.0, "beta": 1.0})
        if item.source_type is SourceType.SELF_DECLARED
        else item
        for item in params_v0.reliabilities
    )
    trusting = params_v0.model_copy(update={"reliabilities": form_first})

    assert raw_probability(application, claims, trusting) == pytest.approx(0.99178, abs=1e-4)


def test_application_with_no_evidence_is_referred_not_rejected(
    rohan: Rohan, params_v0: Params
) -> None:
    application, _ = rohan

    stages = run_pipeline(application, (), params_v0)

    # Nothing is known, so nothing was shown to break policy (D20). A person must look.
    assert stages.resolution == ()
    assert [item.id for item in stages.missing] == [
        "income_verified",
        "tenure_verified",
        "bureau_score_present",
    ]
    assert {result.status for result in stages.policy} == {RuleStatus.NA}
    assert stages.risk.p_raw is None
    assert stages.evidence_confidence.score == 0
    assert stages.decision.label is DecisionLabel.REFER_TO_HUMAN
    assert [reason.code.value for reason in stages.decision.reasons] == [
        *["POLICY_NOT_EVALUABLE"] * 4,
        "RISK_NOT_COMPUTABLE",
        "LOW_EVIDENCE_CONFIDENCE",
    ]


def test_decision_hash_ignores_explanation(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    stages = run_pipeline(application, claims, params_v0)

    first = assemble_trace(
        application, params_v0, stages, Explanation(text="Referred: short tenure.", validated=True)
    )
    reworded = assemble_trace(
        application, params_v0, stages, Explanation(text="Tenure is too short.", validated=False)
    )

    # The explanation is outside the hash: rewording it is not a different decision.
    assert first.decision_hash == reworded.decision_hash == compute_decision_hash(stages)
    assert compute_decision_hash(first.stages) == first.decision_hash

    # Any change to what the engine computed is.
    relabelled = stages.model_copy(
        update={"decision": stages.decision.model_copy(update={"label": DecisionLabel.APPROVE})}
    )
    other_probability = stages.model_copy(
        update={"risk": stages.risk.model_copy(update={"p_raw": 0.5})}
    )
    one_claim_less = stages.model_copy(update={"evidence": stages.evidence[1:]})
    hashes = {
        compute_decision_hash(changed)
        for changed in (stages, relabelled, other_probability, one_claim_less)
    }
    assert len(hashes) == 4


def test_trace_identifies_the_application_and_the_parameters(
    rohan: Rohan, params_v0: Params
) -> None:
    application, claims = rohan
    stages = run_pipeline(application, claims, params_v0)

    trace = assemble_trace(
        application, params_v0, stages, Explanation(text="Referred.", validated=True)
    )

    # D8: the id is derived, not generated, so deciding again gives the same id.
    expected_id = "trc_" + hashlib.sha256(b"T-0001|v0").hexdigest()[:16]
    assert trace.trace_id == trace_id_for("T-0001", "v0") == expected_id
    assert trace_id_for("T-0001", "v1") != expected_id
    assert (trace.application_id, trace.params_version) == ("T-0001", "v0")
    assert trace.stages.llm_calls == ()
    # Not in the chain yet: integrity is attached when a stored trace is read (Phase 3).
    assert trace.integrity is None


def test_claims_of_another_application_are_rejected(rohan: Rohan, params_v0: Params) -> None:
    application, claims = rohan
    stray = make_claim(
        SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 250_000, application_id="T-0002"
    )

    with pytest.raises(ValueError, match="do not belong to application 'T-0001'"):
        run_pipeline(application, (*claims, stray), params_v0)


def test_the_same_source_stating_an_attribute_twice_is_rejected(
    rohan: Rohan, params_v0: Params
) -> None:
    application, claims = rohan
    # Same source and attribute, so the same claim id, with a different value.
    repeated = make_claim(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 95_000)

    with pytest.raises(ValueError, match="same id"):
        run_pipeline(application, (*claims, repeated), params_v0)
