"""Reconstruction gives ``_metadata`` fresh timestamps and versions, so these tests compare the payload without ``_metadata``."""

import json
import uuid
from datetime import datetime, time, timedelta, timezone

import pytest
from hypothesis import given

from protean import Aggregate, Command, Domain, handle
from protean.core.command_handler import BaseCommandHandler
from protean.utils.eventing import Message
from tests.serialization.strategies import (
    Schedule,
    Scheduled,
    assert_message_roundtrip,
    cart_opened_st,
    open_cart_st,
    roundtrip_settings,
    scheduled_st,
)
from tests.shared import init_without_logging

pytestmark = pytest.mark.no_test_domain

LOCAL_MEAN_TIME = datetime(
    1900, 1, 1, 10, tzinfo=timezone(timedelta(hours=5, minutes=53, seconds=28))
)


@roundtrip_settings
@given(cart_opened_st())
def test_event_payload_roundtrips(event):
    assert_message_roundtrip(event)


@roundtrip_settings
@given(open_cart_st())
def test_command_payload_roundtrips(command):
    assert_message_roundtrip(command)


@roundtrip_settings
@given(scheduled_st())
def test_event_with_json_form_fields_roundtrips(event):
    assert_message_roundtrip(event)


def test_raised_event_with_json_form_fields_builds_a_message():
    """An event with UUID, time, timedelta, bytes and set fields hashes and becomes a message (#2378)."""
    schedule = Schedule()
    ref = uuid.UUID("12345678-1234-5678-1234-567812345678")
    schedule.raise_(
        Scheduled(
            ref=ref,
            starts=time(10, 30),
            wait=timedelta(hours=2),
            blob=b"\x00\xffhi",
            tags={"b", "a"},
        )
    )
    [event] = schedule._events

    assert isinstance(hash(event), int)
    message = Message.from_domain_object(event)
    assert message.data == {
        "ref": "12345678-1234-5678-1234-567812345678",
        "starts": "10:30:00",
        "wait": "PT2H",
        "blob": "AP9oaQ==",
        "tags": ["a", "b"],
        "seen": [],
    }
    json.dumps(message.to_dict())


def test_raised_event_writes_a_utc_offset_with_seconds_in_utc():
    """``raise_()`` writes a set item given with a UTC offset with seconds in UTC (#2787, #2990)."""
    schedule = Schedule()
    schedule.raise_(Scheduled(seen={LOCAL_MEAN_TIME}))
    [event] = schedule._events

    assert event.seen == {LOCAL_MEAN_TIME}
    assert event.payload["seen"] == ["1900-01-01T04:06:32+00:00"]


def test_processed_command_holds_a_utc_offset_with_seconds_in_utc():
    """``domain.process()`` hands over in UTC a set item given with a UTC offset with seconds (#2787, #2990)."""
    received = []

    class Venue(Aggregate):
        seen: set[datetime] | None = None

    class OpenVenue(Command):
        seen: set[datetime] | None = None

    class VenueCommandHandler(BaseCommandHandler):
        @handle(OpenVenue)
        def open_venue(self, command):
            received.append(command.seen)

    domain = Domain(name="Venues")
    domain.register(Venue)
    domain.register(OpenVenue, part_of=Venue)
    domain.register(VenueCommandHandler, part_of=Venue)
    init_without_logging(domain)

    with domain.domain_context():
        domain.process(OpenVenue(seen={LOCAL_MEAN_TIME}), asynchronous=False)

    assert received == [{LOCAL_MEAN_TIME}]
    [seen] = received[0]
    assert seen.utcoffset() == timedelta(0)
