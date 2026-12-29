import pytest

from protean import Aggregate, Entity, ValueObject
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)
    state: str | None = field(max_length=25, default=None)
    country: str | None = field(max_length=25, default=None)


class Order(Aggregate):
    customer: "Customer | None" = None


class Customer(Entity, part_of=Order):
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    addresses: list[Address] = field(default_factory=list)


@pytest.mark.postgresql
def test_persisting_and_retrieving_list_of_value_objects(test_domain):
    test_domain.register(Order)
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)

    order = Order(
        customer=Customer(
            name="John",
            email="john@doe.com",
            addresses=[
                Address(
                    street="123 Main St", city="Anytown", state="CA", country="USA"
                ),
                Address(
                    street="321 Side St", city="Anytown", state="CA", country="USA"
                ),
            ],
        )
    )

    test_domain.repository_for(Order).add(order)

    retrieved_order = test_domain.repository_for(Order).get(order.id)

    assert retrieved_order is not None
    assert retrieved_order.customer is not None
    assert retrieved_order.customer.id == order.customer.id
    assert retrieved_order.customer.addresses == [
        Address(street="123 Main St", city="Anytown", state="CA", country="USA"),
        Address(street="321 Side St", city="Anytown", state="CA", country="USA"),
    ]
