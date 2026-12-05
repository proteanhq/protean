"""A class statement gives the Pydantic kinds the ``meta_`` and IR the decorator gives.

Each builder declares the same elements with every public option of their kind
except ``abstract``, one with decorators and one with class statements. Each
builder sits in its own module, so the source lookup of each form finds one
class per name.
"""

import json

import pytest

from protean.utils.reflection import declared_fields
from tests.class_form import shop_class_statements, shop_decorators
from tests.class_form.support import ir_of, meta_of

pytestmark = pytest.mark.no_test_domain

NAMES = [
    "Order",
    "LineItem",
    "Address",
    "PlaceOrder",
    "PlaceOrderV1",
    "OrderPlaced",
    "OrderPlacedV1",
    "GetOrder",
    "OrderSummary",
    "Fulfilment",
]


@pytest.fixture(scope="module")
def forms():
    return (
        shop_decorators.build_with_decorators(),
        shop_class_statements.build_with_class_statements(),
    )


@pytest.mark.parametrize("name", NAMES)
def test_a_class_statement_gives_the_meta_the_decorator_gives(forms, name):
    (_, decorated), (_, declared) = forms

    assert meta_of(declared[name]) == meta_of(decorated[name])


@pytest.mark.parametrize("name", NAMES)
def test_a_class_statement_registers_the_class_itself(forms, name):
    (_, _), (domain, declared) = forms
    records = [
        record
        for kind in domain.registry._elements.values()
        for record in kind.values()
        if record.name == name
    ]

    assert len(records) == 1
    assert records[0].cls is declared[name]


def _without_module(ir, module):
    return json.loads(json.dumps(ir).replace(module.__name__, "shop"))


def test_a_class_statement_gives_the_ir_the_decorator_gives(forms):
    (decorated_domain, _), (declared_domain, _) = forms

    assert _without_module(
        ir_of(declared_domain), shop_class_statements
    ) == _without_module(ir_of(decorated_domain), shop_decorators)


def test_both_forms_add_an_id_to_a_process_manager(forms):
    (_, decorated), (_, declared) = forms

    assert sorted(declared_fields(decorated["Fulfilment"])) == [
        "id",
        "order_id",
        "state",
    ]
    assert sorted(declared_fields(declared["Fulfilment"])) == [
        "id",
        "order_id",
        "state",
    ]
