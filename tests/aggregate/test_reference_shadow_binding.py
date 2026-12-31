"""A link to another aggregate binds its shadow identifier for class and string targets (#2296)."""

import pytest

from protean import Aggregate, DatabaseModel
from protean.fields import auto, field
from protean.fields.association import _Reference
from protean.utils.reflection import attributes


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Buyer(Aggregate):
    buyer_key: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class RenamedOrder(Aggregate):
    buyer = _Reference(Customer)


class RenamedOrderModel(DatabaseModel, part_of=RenamedOrder, database_type="memory"):
    buyer_id = "customer_ref"


class OrderOfBuyer(Aggregate):
    buyer = _Reference(Buyer)


def _order_cls(target):
    class Order(Aggregate):
        buyer = _Reference(target)

    return Order


@pytest.mark.parametrize("target", [Customer, "Customer"], ids=["class", "string"])
def test_reference_shadow_is_bound_and_round_trips(test_domain, target):
    test_domain.register(Customer)
    order_cls = test_domain.register(_order_cls(target))
    test_domain.init(traverse=False)

    _assert_bound_and_round_trips(test_domain, order_cls)


def _assert_bound_and_round_trips(test_domain, order_cls):
    shadow = attributes(order_cls)["buyer_id"]
    assert shadow.field_name == "buyer_id"
    assert shadow.attribute_name == "buyer_id"

    customer = Customer(name="John")
    test_domain.repository_for(Customer).add(customer)
    order = order_cls(buyer=customer)
    test_domain.repository_for(order_cls).add(order)

    reloaded = test_domain.repository_for(order_cls).get(order.id)
    assert reloaded.buyer_id == customer.id


def test_a_link_that_its_model_renames_keeps_its_name_and_round_trips(test_domain):
    test_domain.register(Customer)
    test_domain.register(RenamedOrder)
    test_domain.register(RenamedOrderModel)
    test_domain.init(traverse=False)

    assert RenamedOrderModel.stored_names()["buyer_id"] == "customer_ref"
    _assert_bound_and_round_trips(test_domain, RenamedOrder)


def test_reference_to_target_with_custom_identifier(test_domain):
    test_domain.register(Buyer)
    test_domain.register(OrderOfBuyer)
    test_domain.init(traverse=False)

    shadow = attributes(OrderOfBuyer)["buyer_buyer_key"]
    assert shadow.field_name == "buyer_buyer_key"
    assert shadow.attribute_name == "buyer_buyer_key"

    buyer = Buyer(name="John")
    test_domain.repository_for(Buyer).add(buyer)
    order = OrderOfBuyer(buyer=buyer)
    test_domain.repository_for(OrderOfBuyer).add(order)

    reloaded = test_domain.repository_for(OrderOfBuyer).get(order.id)
    assert reloaded.buyer_buyer_key == buyer.buyer_key
