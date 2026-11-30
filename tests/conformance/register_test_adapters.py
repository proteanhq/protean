"""Register the adapters that ``tests/conformance/test_plugin.py`` runs the suites against.

Each suite fixture in that file copies this module into its child session as
the root ``conftest.py``. The child gets the repository root on
``PYTHONPATH``, so the dotted paths resolve to the modules next to this one.
"""

import pytest

from protean.infra.registry import brokers, caches, event_stores


def pytest_configure(config: pytest.Config) -> None:
    # The main session imports this file to collect doctests, so registering at
    # import time would add these adapters to its global registry.
    brokers.register(
        "out_of_order", "tests.conformance.out_of_order_broker.OutOfOrderBroker"
    )
    caches.register("forgetful", "tests.conformance.forgetful_cache.ForgetfulCache")
    caches.register(
        "volatile", "tests.conformance.shared_volatile_cache.SharedVolatileCache"
    )
    caches.register(
        "failing_put", "tests.conformance.failing_put_cache.FailingPutCache"
    )
    event_stores.register(
        "stale_write", "tests.conformance.stale_write_event_store.StaleWriteEventStore"
    )
