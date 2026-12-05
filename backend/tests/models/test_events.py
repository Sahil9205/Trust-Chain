import json

import pytest
from pydantic import ValidationError

from app.models.application import Application
from app.models.canonical import exact_json
from app.models.claim import Attribute, Claim, SourceType
from app.models.events import (
    ApplicationReceived,
    EventType,
    OutcomeRecorded,
    ParamsUpdated,
    VerificationRecorded,
    event_key,
    verification_key,
)
from app.models.learning import Outcome, ParamsDiff, VerificationReason
from app.models.params import Params
from app.models.trace import DecisionTrace
from tests.conftest import make_claim

Rohan = tuple[Application, tuple[Claim, ...]]


def test_application_payload_survives_storage(rohan: Rohan) -> None:
    # What replay relies on: the payload written to the log, read back as JSON, gives
    # exactly the application and claims that were decided.
    application, claims = rohan
    received = ApplicationReceived(application=application, claims=claims)

    restored = ApplicationReceived.model_validate(json.loads(exact_json(received)))

    assert restored == received
    assert restored.claims == claims


def test_params_payload_survives_storage(params_v0: Params) -> None:
    updated = ParamsUpdated(params=params_v0)

    restored = ParamsUpdated.model_validate(json.loads(exact_json(updated)))

    # Exactly equal, including every float of the risk model: replay must use the same
    # numbers the decision used.
    assert restored.params == params_v0


def test_application_payload_rejects_a_claim_of_another_application(rohan: Rohan) -> None:
    application, claims = rohan
    stray = make_claim(
        SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 250_000, application_id="T-0002"
    )

    with pytest.raises(ValidationError, match="do not belong to application 'T-0001'"):
        ApplicationReceived(application=application, claims=(*claims, stray))


def test_application_payload_rejects_the_same_source_stating_an_attribute_twice(
    rohan: Rohan,
) -> None:
    application, claims = rohan
    repeated = make_claim(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 95_000)

    with pytest.raises(ValidationError, match="only once"):
        ApplicationReceived(application=application, claims=(*claims, repeated))


def test_event_key_is_the_identifier_each_type_is_looked_up_by(
    rohan: Rohan, params_v0: Params, rohan_trace: DecisionTrace
) -> None:
    application, claims = rohan
    received = ApplicationReceived(application=application, claims=claims)

    assert event_key(EventType.APPLICATION_RECEIVED, received.model_dump(mode="json")) == "T-0001"
    assert (
        event_key(EventType.PARAMS_UPDATED, ParamsUpdated(params=params_v0).model_dump(mode="json"))
        == "v0"
    )
    assert (
        event_key(EventType.DECISION_MADE, rohan_trace.model_dump(mode="json"))
        == rohan_trace.trace_id
    )


def test_learning_events_are_keyed_by_what_may_exist_only_once() -> None:
    # One outcome per application, one verification per application and reason, one
    # attribution per decision.
    outcome = OutcomeRecorded(
        application_id="T-0001", trace_id="trc_0123456789abcdef", outcome=Outcome.DEFAULTED
    )
    audit = VerificationRecorded(
        application_id="T-0001",
        reason=VerificationReason.RANDOM_AUDIT,
        truth={Attribute.MONTHLY_INCOME: 61_000.0},
    )
    investigation = audit.model_copy(update={"reason": VerificationReason.MISS_INVESTIGATION})

    assert event_key(EventType.OUTCOME_RECORDED, outcome.model_dump(mode="json")) == "T-0001"
    assert (
        event_key(EventType.VERIFICATION_RECORDED, audit.model_dump(mode="json"))
        == "T-0001|RANDOM_AUDIT"
        == verification_key("T-0001", VerificationReason.RANDOM_AUDIT)
    )
    # The same applicant may be audited at random and investigated after a miss.
    assert (
        event_key(EventType.VERIFICATION_RECORDED, investigation.model_dump(mode="json"))
        == "T-0001|MISS_INVESTIGATION"
    )
    assert (
        event_key(EventType.ATTRIBUTION_COMPUTED, {"attribution": {"trace_id": "trc_ab"}})
        == "trc_ab"
    )


def test_verification_payload_survives_storage() -> None:
    # The truth is keyed by attribute; it must come back from JSON as the same mapping,
    # because attribution and the reliability update read it from the log.
    recorded = VerificationRecorded(
        application_id="T-0001",
        reason=VerificationReason.MISS_INVESTIGATION,
        truth={Attribute.MONTHLY_INCOME: 61_000.5, Attribute.BUREAU_SCORE: 712.0},
    )

    restored = VerificationRecorded.model_validate(json.loads(exact_json(recorded)))

    assert restored == recorded
    assert restored.truth[Attribute.MONTHLY_INCOME] == 61_000.5


def _diff(version: str, parent_version: str) -> ParamsDiff:
    return ParamsDiff(
        version=version,
        parent_version=parent_version,
        outcomes_used=0,
        audits_used=0,
        reliabilities=(),
        calibration_before="identity",
        calibration_after="identity",
        calibration_outcomes=0,
    )


def test_params_update_rejects_a_diff_that_describes_another_version(params_v0: Params) -> None:
    v1 = params_v0.model_copy(update={"version": "v1", "parent_version": "v0"})

    assert ParamsUpdated(params=v1, diff=_diff("v1", "v0")).diff is not None
    with pytest.raises(ValidationError, match="the diff is for v1 -> v2, not for v0 -> v1"):
        ParamsUpdated(params=v1, diff=_diff("v2", "v1"))


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        (EventType.DECISION_MADE, {}),
        (EventType.DECISION_MADE, {"trace_id": ""}),
        (EventType.DECISION_MADE, {"trace_id": 7}),
        (EventType.PARAMS_UPDATED, {"params": {}}),
        (EventType.PARAMS_UPDATED, {"params": "v0"}),
        (EventType.APPLICATION_RECEIVED, {"application_id": "T-0001"}),
        (EventType.OUTCOME_RECORDED, {"outcome": "REPAID"}),
        # A verification without its reason could be mistaken for the other kind.
        (EventType.VERIFICATION_RECORDED, {"application_id": "T-0001"}),
        # The separator inside a part would make two different identifiers look the same.
        (EventType.VERIFICATION_RECORDED, {"application_id": "T|1", "reason": "RANDOM_AUDIT"}),
        (EventType.ATTRIBUTION_COMPUTED, {"trace_id": "trc_ab"}),
    ],
)
def test_keyed_event_without_its_identifier_is_rejected(
    event_type: EventType, payload: dict
) -> None:
    # Such an event could never be found again, and could be written twice.
    with pytest.raises(ValueError, match=event_type.value):
        event_key(event_type, payload)
