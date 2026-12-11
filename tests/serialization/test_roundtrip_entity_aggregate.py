"""Entity equality compares only identity, so these tests rebuild each object from its dict, serialize it again and compare the two dicts."""

import pytest
from hypothesis import given

from tests.serialization.strategies import (
    assert_entity_roundtrip,
    cart_st,
    line_item_st,
    roundtrip_settings,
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
