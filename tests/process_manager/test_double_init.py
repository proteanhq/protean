"""A second ``domain.init()`` on a domain with a process manager raises no error.

The first ``init()`` generates a transition event, such as
``_OrderFulfillmentPMTransition``, whose ``part_of`` is the PM class. On the
second ``init()``, ``_assign_aggregate_clusters`` followed the ``part_of`` links
until it reached a ``BaseAggregate``. A ``BaseProcessManager`` is not a
``BaseAggregate``, so the loop raised
``AttributeError: 'Options' object has no attribute 'part_of'``.
"""

import pytest

from .elements import (
    Order,
    OrderFulfillmentPM,
    OrderPlaced,
    Payment,
    PaymentConfirmed,
    PaymentFailed,
    ShipmentDelivered,
    Shipping,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(Payment)
    test_domain.register(PaymentConfirmed)
    test_domain.register(PaymentFailed)
    test_domain.register(Shipping)
    test_domain.register(ShipmentDelivered)
    test_domain.register(OrderFulfillmentPM)


def test_double_init_with_process_manager(test_domain):
    test_domain.init(traverse=False)
    test_domain.init(traverse=False)
