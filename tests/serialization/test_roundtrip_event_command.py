"""Reconstruction gives ``_metadata`` fresh timestamps and versions, so these tests compare the payload without ``_metadata``."""

import pytest
from hypothesis import given

from tests.serialization.strategies import (
    assert_message_roundtrip,
    cart_opened_st,
    open_cart_st,
    roundtrip_settings,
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
