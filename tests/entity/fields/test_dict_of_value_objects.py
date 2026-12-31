import json

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Dict, String, field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)


class Customer(Entity, part_of="Order"):
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    addresses: dict[str, Address] = field(default_factory=dict)


# Customer is an entity, so a persistence round-trip needs an enclosing aggregate.
class Order(Aggregate):
    customer: Customer | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)


def test_that_a_dict_of_value_objects_can_be_assigned_during_initialization():
    customer = Customer(
        name="John Doe",
        email="john@doe.com",
        addresses={
            "home": Address(street="123 Main St", city="Anytown"),
            "work": Address(street="321 Side St", city="Anytown"),
        },
    )

    assert customer is not None
    assert customer.addresses["home"] == Address(street="123 Main St", city="Anytown")
    assert customer.addresses["work"] == Address(street="321 Side St", city="Anytown")


def test_that_from_dict_builds_each_value_of_a_dict_of_value_objects():
    customer = Customer.from_dict(
        {
            "name": "Jane",
            "email": "jane@doe.com",
            "addresses": {"home": {"street": "1 A St", "city": "Town"}},
        }
    )

    assert isinstance(customer.addresses["home"], Address)
    assert customer.addresses["home"].city == "Town"


def test_that_a_dict_of_value_objects_serializes_to_plain_dicts():
    customer = Customer(
        name="John",
        email="j@d.com",
        addresses={"home": Address(street="1 A St", city="Town")},
    )

    data = customer.to_dict()

    assert data["addresses"] == {"home": {"street": "1 A St", "city": "Town"}}
    # json.dumps raises when the dict still holds a value object.
    json.dumps(data)


def test_that_an_entity_with_a_dict_of_value_objects_is_persisted_and_retrieved(
    test_domain,
):
    order = Order(
        customer=Customer(
            name="John Doe",
            email="john@doe.com",
            addresses={
                "home": Address(street="123 Main St", city="Anytown"),
                "work": Address(street="321 Side St", city="Anytown"),
            },
        )
    )

    test_domain.repository_for(Order).add(order)
    retrieved = test_domain.repository_for(Order).get(order.id)

    assert retrieved.customer.addresses == {
        "home": Address(street="123 Main St", city="Anytown"),
        "work": Address(street="321 Side St", city="Anytown"),
    }


def test_that_a_persisted_dict_of_value_objects_can_be_updated(test_domain):
    order = Order(
        customer=Customer(
            name="John Doe",
            email="john@doe.com",
            addresses={"home": Address(street="123 Main St", city="Anytown")},
        )
    )
    test_domain.repository_for(Order).add(order)

    retrieved = test_domain.repository_for(Order).get(order.id)
    retrieved.customer.addresses = {
        "home": Address(street="123 Main St", city="Anytown"),
        "work": Address(street="456 Side St", city="Anytown"),
    }
    test_domain.repository_for(Order).add(retrieved)

    retrieved = test_domain.repository_for(Order).get(order.id)
    assert len(retrieved.customer.addresses) == 2
    assert retrieved.customer.addresses["work"] == Address(
        street="456 Side St", city="Anytown"
    )


def test_a_field_value_type_is_refused():
    with pytest.raises(ValidationError):
        Dict(value_type=String())


def test_a_value_object_value_type_names_the_annotation_to_use():
    with pytest.raises(ValidationError) as exc:
        Dict(value_type=Address)

    message = (
        "Dict() takes no value_type. To map a string to a value object, "
        "annotate the field, such as `dict[str, Address]`"
    )
    assert exc.value.messages == {"value_type": [message]}
