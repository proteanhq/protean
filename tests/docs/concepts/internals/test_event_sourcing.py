"""``001.py`` is an event-sourced ``Order`` with a ``place`` factory.

The factory builds the order on ``_create_new()``.
"""

import pytest

from protean.exceptions import IncorrectUsageError
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def ordering():
    example = load_example("concepts/internals/event-sourcing/001/domain.py")
    with example.domain.domain_context():
        yield example


def test_place_sets_state_through_the_apply_handler(ordering):
    order = ordering.Order.place("Alice")

    assert order.customer_name == "Alice"
    assert order.status == "PLACED"
    assert order._version == 0
    assert [type(event) for event in order._events] == [ordering.OrderPlaced]
    assert order._events[0].order_id == str(order.id)


def test_each_raised_event_increments_the_version_once(ordering):
    order = ordering.Order.place("Alice")
    order.confirm()

    assert order.status == "CONFIRMED"
    assert order._version == 1


def test_from_events_rebuilds_the_same_state(ordering):
    order = ordering.Order.place("Alice")
    order.confirm()

    rebuilt = ordering.Order.from_events(order._events)

    assert rebuilt.id == order.id
    assert rebuilt.customer_name == "Alice"
    assert rebuilt.status == "CONFIRMED"
    assert rebuilt._version == 1


def test_from_events_rejects_an_empty_list(ordering):
    with pytest.raises(IncorrectUsageError, match="from an empty event list"):
        ordering.Order.from_events([])
