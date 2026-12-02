"""An aggregate's ``Reference`` field binds its shadow identifier field for a
class target and a string target alike (#2296)."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Identifier, Reference, String
from protean.utils.reflection import attributes


class Customer(BaseAggregate):
    name = String(max_length=50)


class Buyer(BaseAggregate):
    buyer_key = Identifier(identifier=True)
    name = String(max_length=50)


def _order_cls(target):
    class Order(BaseAggregate):
        buyer = Reference(target)

    return Order


def _plain_order_cls(target):
    class Order:
        buyer = Reference(target)

    return Order


def _register(test_domain, order_cls, registration):
    if registration == "decorator":
        return test_domain.aggregate(order_cls)
    return test_domain.register(order_cls)


@pytest.mark.parametrize("target", [Customer, "Customer"], ids=["class", "string"])
@pytest.mark.parametrize("registration", ["decorator", "register"])
def test_reference_shadow_is_bound_and_round_trips(test_domain, target, registration):
    test_domain.register(Customer)
    order_cls = _register(test_domain, _order_cls(target), registration)
    test_domain.init(traverse=False)

    _assert_bound_and_round_trips(test_domain, order_cls)


@pytest.mark.parametrize("target", [Customer, "Customer"], ids=["class", "string"])
def test_plain_class_reference_shadow_is_bound_and_round_trips(test_domain, target):
    test_domain.register(Customer)
    order_cls = test_domain.aggregate(_plain_order_cls(target))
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


def test_reference_with_referenced_as_binds_custom_shadow_name(test_domain):
    class Order(BaseAggregate):
        buyer = Reference(Customer, referenced_as="customer_ref")

    test_domain.register(Customer)
    test_domain.register(Order)
    test_domain.init(traverse=False)

    shadow = attributes(Order)["customer_ref"]
    assert shadow.field_name == "customer_ref"
    assert shadow.attribute_name == "customer_ref"

    customer = Customer(name="John")
    test_domain.repository_for(Customer).add(customer)
    order = Order(buyer=customer)
    test_domain.repository_for(Order).add(order)

    reloaded = test_domain.repository_for(Order).get(order.id)
    assert reloaded.customer_ref == customer.id


def test_reference_to_target_with_custom_identifier(test_domain):
    class Order(BaseAggregate):
        buyer = Reference(Buyer)

    test_domain.register(Buyer)
    test_domain.register(Order)
    test_domain.init(traverse=False)

    shadow = attributes(Order)["buyer_buyer_key"]
    assert shadow.field_name == "buyer_buyer_key"
    assert shadow.attribute_name == "buyer_buyer_key"

    buyer = Buyer(name="John")
    test_domain.repository_for(Buyer).add(buyer)
    order = Order(buyer=buyer)
    test_domain.repository_for(Order).add(order)

    reloaded = test_domain.repository_for(Order).get(order.id)
    assert reloaded.buyer_buyer_key == buyer.buyer_key
