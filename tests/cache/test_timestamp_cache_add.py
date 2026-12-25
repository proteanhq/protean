"""``Cache.add`` sets each ``timestamp(on="save")`` field of a projection before it caches the data."""

import datetime
from datetime import UTC, timedelta

import pytest

from protean import Projection
from protean.exceptions import ValidationError
from protean.fields import Identifier, Integer, timestamp
from tests.shared import FrozenClock

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
T2 = T1 + timedelta(hours=1)


class OrderSummary(Projection, cache="default"):
    order_id: Identifier(identifier=True)
    total: Integer()
    built_at: datetime.datetime = timestamp(on="create")
    refreshed_at: datetime.datetime = timestamp(on="save")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(OrderSummary)
    test_domain.init(traverse=False)


def test_add_sets_the_save_role_on_the_object_and_the_cached_data(test_domain):
    clock = FrozenClock(T1)
    test_domain.clock = clock
    cache = test_domain.cache_for(OrderSummary)
    summary = OrderSummary(order_id="ord-1", total=40)
    clock.advance(T2 - T1)

    cache.add(summary)

    assert summary.refreshed_at == T2
    assert summary.built_at == T1
    cached = cache.get(cache.key_for(OrderSummary, "ord-1"))
    assert cached.refreshed_at == T2
    assert cached.built_at == T1


def test_get_refuses_a_cached_payload_without_its_time_fields(test_domain):
    test_domain.clock = FrozenClock(T1)
    cache = test_domain.cache_for(OrderSummary)
    key = cache.key_for(OrderSummary, "ord-1")
    cache._adapter.put(key, {"order_id": "ord-1", "total": 40}, None)

    with pytest.raises(ValidationError) as exc:
        cache.get(key)

    assert exc.value.messages == {
        "built_at": ["is required"],
        "refreshed_at": ["is required"],
    }
