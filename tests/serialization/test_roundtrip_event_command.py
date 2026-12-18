"""Reconstruction gives ``_metadata`` fresh timestamps and versions, so these tests compare the payload without ``_metadata``."""

import json
import uuid
from datetime import time, timedelta

import pytest
from hypothesis import given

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

pytestmark = pytest.mark.no_test_domain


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
    }
    json.dumps(message.to_dict())
