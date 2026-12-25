from uuid import uuid4

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields import HasMany, field
from protean.fields import ValueObject as ValueObjectField


class Location(ValueObject):
    latitude: float = 0.0
    longitude: float = 0.0


class Address(ValueObject):
    street: str = field(default="", min_length=0)
    city: str = field(default="", min_length=0)
    location = ValueObjectField(Location)


class Shop(Entity, part_of="Mall"):
    name: str = field(default="", min_length=0)
    address = ValueObjectField(Address)


class Mall(Aggregate):
    id: str = field(
        identifier=True, default_factory=lambda: str(uuid4()), max_length=50
    )
    name: str = field(default="", min_length=0)
    shops = HasMany(Shop)


class Node(ValueObject):
    name: str = field(default="", min_length=0)
    child = ValueObjectField("Node")


class Tree(Aggregate):
    root = ValueObjectField(Node)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Location)
    test_domain.register(Address)
    test_domain.register(Mall)
    test_domain.register(Shop)
    test_domain.register(Node)
    test_domain.register(Tree)
    test_domain.init(traverse=False)


def test_one_level_flattened_argument_raises():
    with pytest.raises(ValidationError) as exc:
        Shop(name="Books", address_street="1 Main St")

    assert exc.value.messages == {
        "address_street": ["Pass address=Address(...) instead"]
    }


def test_one_level_flattened_argument_through_the_aggregate_raises():
    with pytest.raises(ValidationError) as exc:
        Mall(name="Central", shops=[Shop(name="Books", address_street="1 Main St")])

    assert exc.value.messages == {
        "address_street": ["Pass address=Address(...) instead"]
    }


def test_nested_vo_passed_as_object():
    shop = Shop(
        name="Books",
        address=Address(
            street="1 Main St",
            location=Location(latitude=12.5, longitude=77.6),
        ),
    )

    assert shop.address.street == "1 Main St"
    assert shop.address.location == Location(latitude=12.5, longitude=77.6)


def test_two_level_flattened_argument_is_rejected():
    with pytest.raises(ValidationError) as exc:
        Shop(name="Books", address_location_latitude=12.5)

    assert exc.value.messages == {
        "address_location_latitude": ["Pass address=Address(...) instead"]
    }


def test_flattened_argument_of_a_value_object_that_embeds_itself_raises():
    with pytest.raises(ValidationError) as exc:
        Tree(root_child_name="leaf")

    assert exc.value.messages == {"root_child_name": ["Pass root=Node(...) instead"]}
