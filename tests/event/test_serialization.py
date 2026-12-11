import json
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.fields import Date, DateTime, Identifier, String
from protean.utils.eventing import Message
from tests.event.elements import Person, PersonAdded


class PersonWithDates(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    registered_at: DateTime()


class PersonRegisteredWithDate(BaseEvent):
    id: Identifier(required=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    registered_at: DateTime()


class PersonScheduled(BaseEvent):
    id: Identifier(required=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    scheduled_on: Date()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonAdded, part_of=Person)
    test_domain.register(PersonWithDates)
    test_domain.register(PersonRegisteredWithDate, part_of=PersonWithDates)
    test_domain.register(PersonScheduled, part_of=PersonWithDates)
    test_domain.init(traverse=False)


def test_that_message_has_unique_identifier():
    event = PersonAdded(id=str(uuid4()), first_name="John", last_name="Doe")

    assert hasattr(event, "id")
    try:
        UUID(str(event.id))
    except ValueError:
        pytest.fail("Event ID is not valid UUID")


def test_that_event_messages_have_the_right_type():
    event = PersonAdded(id=str(uuid4()), first_name="John", last_name="Doe")

    assert hasattr(PersonAdded, "__type__")
    assert PersonAdded.__type__ == "Test.PersonAdded.v1"

    assert event._metadata.headers.type == "Test.PersonAdded.v1"


def test_event_payload_construction():
    person_id = str(uuid4())
    event = PersonAdded(id=person_id, first_name="John", last_name="Doe", age=35)

    payload = event.payload
    assert payload == {
        "id": person_id,
        "first_name": "John",
        "last_name": "Doe",
        "age": 35,
    }

    assert "_metadata" not in payload


def test_stringified_message():
    person_id = str(uuid4())
    event = PersonAdded(id=person_id, first_name="John", last_name="Doe", age=42)

    event_dict = event.to_dict()

    assert "first_name" in event_dict
    assert "last_name" in event_dict
    assert "age" in event_dict
    assert "_metadata" in event_dict

    json_str = json.dumps(event_dict, default=str)
    parsed = json.loads(json_str)

    assert parsed["first_name"] == "John"
    assert parsed["last_name"] == "Doe"
    assert parsed["age"] == 42
    assert parsed["_metadata"]["headers"]["type"] == "Test.PersonAdded.v1"


def test_reconstruction_of_event_from_message():
    person_id = str(uuid4())
    original = PersonAdded(id=person_id, first_name="John", last_name="Doe", age=30)

    message = Message.from_domain_object(original)
    reconstructed = message.to_domain_object()

    assert isinstance(reconstructed, PersonAdded)
    assert reconstructed.id == person_id
    assert reconstructed.first_name == "John"
    assert reconstructed.last_name == "Doe"
    assert reconstructed.age == 30


def test_that_dates_in_message_are_serialized_and_deserialized():
    person_id = str(uuid4())
    now = datetime.now(UTC)

    event = PersonRegisteredWithDate(
        id=person_id,
        first_name="John",
        last_name="Doe",
        registered_at=now,
    )

    payload = event.payload
    assert payload["registered_at"] == now.isoformat()

    event_dict = event.to_dict()
    json_str = json.dumps(event_dict, default=str)
    parsed = json.loads(json_str)
    assert parsed["registered_at"] == now.isoformat()

    message = Message.from_domain_object(event)
    reconstructed = message.to_domain_object()

    assert isinstance(reconstructed, PersonRegisteredWithDate)
    assert reconstructed.registered_at == now


def test_that_date_field_in_message_is_serialized_and_deserialized():
    # A plain date needs its own branch in `as_dict`, or the raw date reaches
    # the `json.dumps` call in `compute_checksum` and raises.
    scheduled_on = date(2024, 1, 2)
    event = PersonScheduled(
        id=str(uuid4()),
        first_name="John",
        last_name="Doe",
        scheduled_on=scheduled_on,
    )

    assert event.payload["scheduled_on"] == scheduled_on.isoformat()

    # `from_domain_object` calls `compute_checksum`, which raises on a value
    # that JSON cannot encode.
    message = Message.from_domain_object(event)

    parsed = json.loads(json.dumps(event.to_dict()))
    assert parsed["scheduled_on"] == scheduled_on.isoformat()

    reconstructed = message.to_domain_object()
    assert isinstance(reconstructed, PersonScheduled)
    assert reconstructed.scheduled_on == scheduled_on
