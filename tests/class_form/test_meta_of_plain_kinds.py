"""A class statement stores each class keyword in ``meta_``, with a default for each option left out.

The builder declares one element of each kind with every public option of the kind
except ``abstract``. A string names an element class.
"""

import pytest

from tests.class_form import plain_class_statements
from tests.class_form.support import meta_of

pytestmark = pytest.mark.no_test_domain

EXPECTED = {
    "OrderService": {
        "part_of": "Order",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "Pricing": {
        "part_of": ["Order", "Cart"],
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderCommands": {
        "part_of": "Order",
        "timeout": 5.0,
        "retries": 2,
        "backoff": "fixed",
        "retry_exceptions": ["ValueError"],
        "sequential_by": "name",
        "subscription_type": "STREAM",
        "subscription_profile": "PRODUCTION",
        "subscription_config": {"batch_size": 5},
        "suppress_checks": (),
        "abstract": False,
        "stream_category": "shop::orders:command",
        "deprecated": {"since": "0.18"},
    },
    "OrderEvents": {
        "part_of": "Order",
        "source_stream": "shop::orders",
        "stream_category": "shop::orders",
        "retries": 2,
        "backoff": "fixed",
        "retry_exceptions": ["ValueError"],
        "sequential_by": "order_id",
        "subscription_type": "STREAM",
        "subscription_profile": "PRODUCTION",
        "subscription_config": {"batch_size": 5},
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderSummaryProjector": {
        "projector_for": "OrderSummary",
        "aggregates": ["Order"],
        "stream_categories": ["shop::orders"],
        "retries": 2,
        "backoff": "fixed",
        "retry_exceptions": ["ValueError"],
        "sequential_by": "order_id",
        "subscription_type": "STREAM",
        "subscription_profile": "PRODUCTION",
        "subscription_config": {"batch_size": 5},
        "idempotent": True,
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderQueries": {
        "part_of": "OrderSummary",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderRepository": {
        "part_of": "Order",
        "database_type": "memory",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderModel": {
        "part_of": "Order",
        "database_type": "memory",
        "schema_name": "orders",
        "suppress_checks": (),
        "abstract": False,
        "indexes": (),
        "deprecated": {"since": "0.18"},
    },
    "Payments": {
        "broker": "default",
        "stream": "payments",
        "suppress_checks": (),
        "idempotent": True,
        "database": "default",
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderPlacedV1ToV2": {
        "event_type": "OrderPlaced",
        "from_version": 1,
        "to_version": 2,
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "CartRepository": {
        "part_of": "Cart",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
}


@pytest.fixture(scope="module")
def built():
    domain, declared = plain_class_statements.build_with_class_statements()
    yield domain, declared
    domain.close()


@pytest.mark.parametrize("name", EXPECTED)
def test_a_class_statement_stores_its_keywords(built, name):
    _, declared = built

    assert meta_of(declared[name]) == EXPECTED[name]


@pytest.mark.parametrize("name", EXPECTED)
def test_a_class_statement_registers_the_class_itself(built, name):
    domain, declared = built
    records = [
        record
        for kind in domain.registry._elements.values()
        for record in kind.values()
        if record.name == name
    ]

    assert len(records) == 1
    assert records[0].cls is declared[name]
