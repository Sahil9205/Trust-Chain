import json

import pytest

from app.engine.replay import replay_trace
from app.models.application import Application
from app.models.canonical import exact_json
from app.models.claim import Attribute, Claim, SourceType
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.decisions import decide
from tests.conftest import make_claim

Rohan = tuple[Application, tuple[Claim, ...]]


def _with_bureau_threshold(params: Params, threshold: float) -> Params:
    """`params` with the HARD bureau-score rule moved, under the same version name."""
    pack = params.policy_pack
    rules = type(pack.rules)(
        rule.model_copy(update={"threshold": threshold}) if rule.id == "bureau_score" else rule
        for rule in pack.rules
    )
    return params.model_copy(update={"policy_pack": pack.model_copy(update={"rules": rules})})


def test_replay_of_an_unchanged_decision_matches(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    application, claims = rohan

    result = replay_trace(application, claims, params_v0, rohan_trace)

    assert result.match
    assert result.diff == ()
    assert result.replayed_hash == result.stored_hash == rohan_trace.decision_hash
    assert (result.trace_id, result.params_version) == (rohan_trace.trace_id, "v0")


def test_replay_matches_after_a_round_trip_through_json(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    # What really happens: the trace and the parameters come back from the audit log as
    # JSON text, not as the objects the decision was made with.
    application, claims = rohan
    stored = DecisionTrace.model_validate(json.loads(exact_json(rohan_trace)))
    params = Params.model_validate(json.loads(exact_json(params_v0)))

    assert replay_trace(application, claims, params, stored).match


def test_replay_ignores_the_explanation(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    # The explanation is wording, not part of what was decided (D6).
    application, claims = rohan
    explanation = rohan_trace.stages.explanation.model_copy(update={"text": "Reworded."})
    reworded = rohan_trace.model_copy(
        update={"stages": rohan_trace.stages.model_copy(update={"explanation": explanation})}
    )

    assert replay_trace(application, claims, params_v0, reworded).match


def test_replay_reports_diff(rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace) -> None:
    # The stored decision was made with the bureau rule at 650; Rohan's score is 760.
    # Replayed against a snapshot where the rule says 800, the rule fails and he is rejected.
    application, claims = rohan
    altered = _with_bureau_threshold(params_v0, 800)

    result = replay_trace(application, claims, altered, rohan_trace)

    assert not result.match
    assert result.replayed_hash != result.stored_hash
    by_path = {item.path: item for item in result.diff}
    label = by_path["decision.label"]
    assert (label.stage, label.stored, label.replayed) == ("decision", "REFER_TO_HUMAN", "REJECT")
    # The bureau rule is the second rule of the pack.
    status = by_path["policy[1].status"]
    assert (status.stage, status.stored, status.replayed) == ("policy", "pass", "fail")
    threshold = by_path["policy[1].threshold"]
    assert (threshold.stored, threshold.replayed) == (650, 800)
    # Stages the change does not reach are not reported: the evidence, what it resolved
    # to and the probability are the same under both snapshots.
    untouched = {"intake", "evidence", "provenance", "conflicts", "resolution", "missing", "risk"}
    assert untouched.isdisjoint(item.stage for item in result.diff)


def test_replay_detects_a_stored_trace_whose_label_was_changed(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    # The stored hash was left alone, so it still equals the replayed one. The stages
    # themselves no longer do, and that alone must fail the replay.
    application, claims = rohan
    decision = rohan_trace.stages.decision.model_copy(update={"label": DecisionLabel.APPROVE})
    forged = rohan_trace.model_copy(
        update={"stages": rohan_trace.stages.model_copy(update={"decision": decision})}
    )

    result = replay_trace(application, claims, params_v0, forged)

    assert result.replayed_hash == result.stored_hash
    assert not result.match
    assert [(item.path, item.stored, item.replayed) for item in result.diff] == [
        ("decision.label", "APPROVE", "REFER_TO_HUMAN")
    ]


def test_replay_detects_a_stored_hash_that_was_changed(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    application, claims = rohan
    forged = rohan_trace.model_copy(update={"decision_hash": "f" * 64})

    result = replay_trace(application, claims, params_v0, forged)

    assert not result.match
    assert result.diff == ()
    assert (result.stored_hash, result.replayed_hash) == ("f" * 64, rohan_trace.decision_hash)


def test_replay_with_different_evidence_reports_the_missing_claim(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    # Without the employer's answer there is no tenure conflict and no verified tenure.
    application, claims = rohan
    fewer = tuple(
        claim for claim in claims if claim.source_type is not SourceType.EMPLOYER_VERIFICATION
    )

    result = replay_trace(application, fewer, params_v0, rohan_trace)

    assert not result.match
    paths = {item.path for item in result.diff}
    # One conflict was stored and none is replayed: the list entry has no counterpart.
    conflict = next(item for item in result.diff if item.path == "conflicts[0]")
    assert conflict.stored is not None and conflict.replayed is None
    assert {"evidence", "conflicts", "missing", "risk"} <= {item.stage for item in result.diff}
    # Nothing was missing in the stored decision; the replay misses the tenure verification.
    missing = next(item for item in result.diff if item.path == "missing[0]")
    assert missing.stored is None and missing.replayed["id"] == "tenure_verified"
    assert "evidence[6]" in paths  # seven claims were stored, six are replayed


def test_differences_beyond_the_sixth_decimal_are_not_differences(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    # The decision hash is taken over six-decimal floats, so that another machine's last
    # bits cannot break a replay. The diff must follow the same rule.
    application, claims = rohan
    risk = rohan_trace.stages.risk
    nudged = rohan_trace.model_copy(
        update={
            "stages": rohan_trace.stages.model_copy(
                update={"risk": risk.model_copy(update={"p_raw": risk.p_raw + 1e-9})}
            )
        }
    )

    result = replay_trace(application, claims, params_v0, nudged)

    assert result.match
    assert result.diff == ()


def test_replay_refuses_a_different_parameter_version(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    application, claims = rohan
    newer = params_v0.model_copy(update={"version": "v1", "parent_version": "v0"})

    with pytest.raises(ValueError, match="decided under params v0, not v1"):
        replay_trace(application, claims, newer, rohan_trace)


def test_replay_refuses_another_application(params_v0: Params, rohan_trace: DecisionTrace) -> None:
    other = Application(
        application_id="T-0002",
        requested_amount=200_000,
        tenor_months=36,
        as_of=rohan_trace.stages.intake.as_of,
    )
    claims = (
        make_claim(SourceType.BUREAU_API, Attribute.BUREAU_SCORE, 760, application_id="T-0002"),
    )

    with pytest.raises(ValueError, match="is for application 'T-0001'"):
        replay_trace(other, claims, params_v0, rohan_trace)


def test_replay_of_a_fresh_decision_always_matches(rohan: Rohan, trained_params: Params) -> None:
    # With the really trained model, whose coefficients have many decimals.
    application, claims = rohan
    stored = decide(application, claims, trained_params)

    assert replay_trace(application, claims, trained_params, stored).match
