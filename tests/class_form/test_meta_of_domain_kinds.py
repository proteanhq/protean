"""A class statement stores each class keyword in ``meta_``, with a default for each option left out.

The builder declares one element of each kind with every public option of the kind
except ``abstract``. A string names an element class.
"""

import pytest

from protean import Index
from tests.class_form import shop_class_statements
from tests.class_form.support import meta_of

pytestmark = pytest.mark.no_test_domain

EXPECTED = {
    "Order": {
        "auto_add_id_field": True,
        "fact_events": True,
        "indexes": (Index("name"),),
        "database": "default",
        "stream_category": "shop::orders",
        "limit": 50,
        "suppress_checks": ("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        "reserved": ("legacy",),
        "is_event_sourced": False,
        "abstract": False,
        "aggregate_cluster": "Order",
        "schema_name": "order",
        "deprecated": {"since": "0.18"},
    },
    "LineItem": {
        "auto_add_id_field": True,
        "indexes": (Index("sku"),),
        "part_of": "Order",
        "limit": 20,
        "suppress_checks": ("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        "abstract": False,
        "aggregate_cluster": "Order",
        "schema_name": "line_item",
        "deprecated": {"since": "0.18"},
        "database": "default",
    },
    "Address": {
        "part_of": "Order",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "PlaceOrder": {
        "part_of": "Order",
        "suppress_checks": (),
        "version": 2,
        "superseded_by": None,
        "lenient": True,
        "abstract": False,
        "aggregate_cluster": "Order",
        "is_fact_event": False,
        "deprecated": {"since": "0.18"},
    },
    "PlaceOrderV1": {
        "part_of": "Order",
        "version": 1,
        "superseded_by": "PlaceOrder",
        "abstract": False,
        "aggregate_cluster": "Order",
        "is_fact_event": False,
        "suppress_checks": (),
        "lenient": None,
        "deprecated": None,
    },
    "OrderPlaced": {
        "part_of": "Order",
        "published": True,
        "suppress_checks": (),
        "version": 2,
        "superseded_by": None,
        "lenient": False,
        "abstract": False,
        "aggregate_cluster": "Order",
        "is_fact_event": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderPlacedV1": {
        "part_of": "Order",
        "version": 1,
        "superseded_by": "OrderPlaced",
        "abstract": False,
        "aggregate_cluster": "Order",
        "is_fact_event": False,
        "published": False,
        "suppress_checks": (),
        "lenient": None,
        "deprecated": None,
    },
    "GetOrder": {
        "part_of": "OrderSummary",
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
    },
    "OrderSummary": {
        "cache": None,
        "externally_populated": False,
        "indexes": (Index("name"),),
        "order_by": ("name",),
        "database": "default",
        "limit": 10,
        "suppress_checks": (),
        "abstract": False,
        "schema_name": "order_summary",
        "deprecated": {"since": "0.18"},
    },
    "Fulfilment": {
        "stream_category": "shop::fulfilment",
        "stream_categories": ["shop::orders"],
        "aggregates": ["Order"],
        "sequential_by": True,
        "subscription_type": "STREAM",
        "subscription_profile": "PRODUCTION",
        "subscription_config": {"batch_size": 5},
        "suppress_checks": (),
        "abstract": False,
        "deprecated": {"since": "0.18"},
        "aggregate_cluster": "Fulfilment",
    },
}


@pytest.fixture(scope="module")
def built():
    domain, declared = shop_class_statements.build_with_class_statements()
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
