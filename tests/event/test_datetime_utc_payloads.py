"""An event's ``DateTime`` field holds a UTC-aware value, whether assigned or loaded from a payload."""

from datetime import UTC, datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.exceptions import DeserializationError
from protean.fields import DateTime, Identifier
from protean.utils.eventing import Message

NINE_UTC = datetime(2026, 1, 1, 9, tzinfo=UTC)


class Meeting(BaseAggregate):
    meeting_id = Identifier(identifier=True)


class MeetingScheduled(BaseEvent):
    meeting_id = Identifier(identifier=True)
    at = DateTime()
    moment = DateTime(choices=[datetime(2026, 1, 1, 9)])


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Meeting)
    test_domain.register(MeetingScheduled, part_of=Meeting)
    test_domain.init(traverse=False)


def _load(test_domain, data):
    raw = {
        "data": {"meeting_id": "m-1", **data},
        "metadata": {
            "headers": {
                "id": "msg-1",
                "type": MeetingScheduled.__type__,
                "time": "2026-01-01T00:00:00+00:00",
                "stream": "test::meeting-m-1",
            },
            "envelope": {"specversion": "1.0"},
            "domain": {
                "fqn": "tests.MeetingScheduled",
                "kind": "EVENT",
                "origin_stream": None,
                "stream_category": "test::meeting",
                "version": 1,
                "sequence_id": "0",
                "asynchronous": True,
            },
        },
    }
    with test_domain.domain_context():
        return Message.deserialize(raw, validate=False).to_domain_object()


def test_naive_value_serializes_with_a_utc_offset():
    event = MeetingScheduled(meeting_id="m-1", at=datetime(2026, 1, 1, 9))

    assert event.to_dict()["at"] == "2026-01-01T09:00:00+00:00"


def test_naive_payload_string_is_read_as_utc(test_domain):
    event = _load(test_domain, {"at": "2026-01-01T09:00:00"})

    assert event.at == NINE_UTC
    assert event.at.tzinfo is UTC


@pytest.mark.parametrize(
    "payload", ["2026-01-01T09:00:00", "2026-01-01T09:00:00+00:00"]
)
def test_payload_string_matches_a_naive_choice(test_domain, payload):
    event = _load(test_domain, {"moment": payload})

    assert event.moment == NINE_UTC
    assert event.moment.tzinfo is UTC


@pytest.mark.parametrize("payload", ["2026-01-01T10:00:00+00:00", "not a datetime"])
def test_payload_string_outside_the_choices_raises_on_the_field(test_domain, payload):
    with pytest.raises(DeserializationError) as exc:
        _load(test_domain, {"moment": payload})

    assert "{'moment': ['Input should be" in str(exc.value)
