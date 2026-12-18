from uuid import uuid4

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.fields import HasMany, field
from protean.fields import ValueObject as ValueObjectField


def make_ref() -> str:
    return str(uuid4())


class Address(ValueObject):
    street: str = field(default="", min_length=0)
    ref: str = field(default_factory=make_ref, init=False)


class LineItem(Entity):
    sku: str = field(default="", min_length=0)
    checked: bool = field(default=False, init=False)


class Order(Aggregate):
    status: str = field(default="DRAFT", init=False)
    address = ValueObjectField(Address)
    items = HasMany(LineItem)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Address)
    test_domain.register(Order)
    test_domain.register(LineItem, part_of=Order)
    test_domain.init(traverse=False)


@pytest.mark.database
def test_the_provider_restores_init_false_values(test_domain):
    order = Order(address=Address(street="Main"), items=[LineItem(sku="A")])
    order.status = "PLACED"
    order.items[0].checked = True
    test_domain.repository_for(Order).add(order)

    loaded = test_domain.repository_for(Order).get(order.id)

    assert loaded.status == "PLACED"
    assert loaded.address.ref == order.address.ref
    assert len(loaded.items) == 1
    assert loaded.items[0].checked is True
    assert not loaded.state_.is_changed
