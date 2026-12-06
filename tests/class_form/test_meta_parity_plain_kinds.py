"""A class statement gives the handlers, services and persistence kinds the
``meta_`` and IR the decorator gives.

Each builder declares the same elements with every public option of their kind
except ``abstract``. ``EventSourcedRepository`` has no decorator, so its class
statement is compared with ``domain.register(cls, **options)``.
"""

import json

import pytest

from tests.class_form import plain_class_statements, plain_decorators
from tests.class_form.support import ir_of, meta_of

pytestmark = pytest.mark.no_test_domain

NAMES = [
    "OrderService",
    "Pricing",
    "OrderCommands",
    "OrderEvents",
    "OrderSummaryProjector",
    "OrderQueries",
    "OrderRepository",
    "OrderModel",
    "Payments",
    "OrderPlacedV1ToV2",
    "CartRepository",
]


@pytest.fixture(scope="module")
def forms():
    return (
        plain_decorators.build_with_decorators(),
        plain_class_statements.build_with_class_statements(),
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
        ir_of(declared_domain), plain_class_statements
    ) == _without_module(ir_of(decorated_domain), plain_decorators)
