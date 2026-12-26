"""Entity equality compares only identity, so these tests rebuild each object from its dict, serialize it again and compare the two dicts."""

import pytest
from hypothesis import given

from tests.serialization.strategies import (
    assert_entity_roundtrip,
    cart_st,
    line_item_st,
    roundtrip_settings,
    schedule_st,
)

# The fields whose JSON form is text, a list or an object, compared one by one because
# aggregate equality compares only the id.
SCHEDULE_FIELDS = (
    "ref",
    "starts",
    "wait",
    "blob",
    "tags",
    "seen",
    "refs",
    "times",
    "waits",
    "blobs",
    "ref_set",
    "named_waits",
    "slot",
)

pytestmark = pytest.mark.no_test_domain


@roundtrip_settings
@given(line_item_st())
def test_entity_roundtrips(entity):
    assert_entity_roundtrip(entity)


@roundtrip_settings
@given(cart_st())
def test_aggregate_with_associations_roundtrips(aggregate):
    """The cart holds a value object, ``LineItem`` children in a HasMany and a ``Coupon`` in a HasOne."""
    assert_entity_roundtrip(aggregate)


@roundtrip_settings
@given(schedule_st())
def test_json_form_fields_rebuild_equal_values(aggregate):
    """A UUID, time, timedelta, bytes and set value round-trips at the field level, in a list and in a dict."""
    assert_entity_roundtrip(aggregate)
    rebuilt = type(aggregate).from_dict(aggregate.to_dict(), rebuild=True)
    for name in SCHEDULE_FIELDS:
        assert getattr(rebuilt, name) == getattr(aggregate, name), name
