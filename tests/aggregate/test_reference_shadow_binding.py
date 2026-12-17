"""An aggregate's ``Reference`` binds its shadow identifier for class and string targets (#2296)."""

import pytest

from protean import Aggregate
from protean.fields import Identifier, Reference, String
from protean.utils.reflection import attributes


class Customer(Aggregate):
    name = String(max_length=50)


class Buyer(Aggregate):
    buyer_key = Identifier(identifier=True)
    name = String(max_length=50)


class OrderWithReferencedAs(Aggregate):
    buyer = Reference(Customer, referenced_as="customer_ref")


class OrderOfBuyer(Aggregate):
    buyer = Reference(Buyer)


def _order_cls(target):
    class Order(Aggregate):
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
    test_domain.register(Customer)
    test_domain.register(OrderWithReferencedAs)
    test_domain.init(traverse=False)

    shadow = attributes(OrderWithReferencedAs)["customer_ref"]
    assert shadow.field_name == "customer_ref"
    assert shadow.attribute_name == "customer_ref"

    customer = Customer(name="John")
    test_domain.repository_for(Customer).add(customer)
    order = OrderWithReferencedAs(buyer=customer)
    test_domain.repository_for(OrderWithReferencedAs).add(order)

    reloaded = test_domain.repository_for(OrderWithReferencedAs).get(order.id)
    assert reloaded.customer_ref == customer.id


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
