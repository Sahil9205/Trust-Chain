import json

import pytest
from pydantic import ValidationError

from app.models.application import Application
from app.models.canonical import exact_json
from app.models.claim import Attribute, Claim, SourceType
from app.models.events import ApplicationReceived, EventType, ParamsUpdated, event_key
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


def test_event_types_without_an_identifier_have_no_key() -> None:
    assert event_key(EventType.OUTCOME_RECORDED, {"application_id": "T-0001"}) is None


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        (EventType.DECISION_MADE, {}),
        (EventType.DECISION_MADE, {"trace_id": ""}),
        (EventType.DECISION_MADE, {"trace_id": 7}),
        (EventType.PARAMS_UPDATED, {"params": {}}),
        (EventType.PARAMS_UPDATED, {"params": "v0"}),
        (EventType.APPLICATION_RECEIVED, {"application_id": "T-0001"}),
    ],
)
def test_keyed_event_without_its_identifier_is_rejected(
    event_type: EventType, payload: dict
) -> None:
    # Such an event could never be found again, and could be written twice.
    with pytest.raises(ValueError, match=event_type.value):
        event_key(event_type, payload)
