import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import value_object_fields


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)
    postal_code: str | None = field(max_length=10, default=None)


class Balance(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")


class User(Aggregate):
    name: str = field(max_length=50)
    age: int | None = None
    address: Address | None = None


class Account(Aggregate):
    email: str = field(max_length=255)
    balance: Balance | None = None
    primary_address: Address | None = None


class PersonWithoutValueObjects(Aggregate):
    name: str = field(max_length=50)
    age: int | None = None


class ProductWithStringRef(Aggregate):
    name: str | None = field(max_length=100, default=None)
    shipping_address: "Address | None" = None


class OrderItem(Entity):
    name: str | None = field(max_length=100, default=None)
    price: Balance | None = None


class ComplexEntity(Aggregate):
    name: str | None = field(max_length=100, default=None)
    age: int | None = None
    address: Address | None = None
    balance: Balance | None = None


def test_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert embedded_value_object_cls(vo_fields["address"]) is Address


def test_value_object_fields_multiple_value_objects():
    vo_fields = value_object_fields(Account)

    assert len(vo_fields) == 2
    assert embedded_value_object_cls(vo_fields["balance"]) is Balance
    assert embedded_value_object_cls(vo_fields["primary_address"]) is Address


def test_value_object_fields_on_element_without_value_objects():
    vo_fields = value_object_fields(PersonWithoutValueObjects)

    assert len(vo_fields) == 0
    assert vo_fields == {}


def test_value_object_fields_on_instance(test_domain):
    test_domain.register(User)
    user = User(name="John Doe", age=30)
    vo_fields = value_object_fields(user)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert embedded_value_object_cls(vo_fields["address"]) is Address


def test_value_object_fields_excludes_non_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert "name" not in vo_fields
    assert "age" not in vo_fields
    assert embedded_value_object_cls(vo_fields["address"]) is Address


def test_value_object_fields_on_non_element():
    class Dummy:
        pass

    with pytest.raises(IncorrectUsageError) as exception:
        value_object_fields(Dummy)

    assert exception.value.args[0] == (
        "<class 'test_value_object_fields.test_value_object_fields_on_non_element.<locals>.Dummy'> "
        "does not have fields"
    )


def test_value_object_fields_with_string_reference():

    vo_fields = value_object_fields(ProductWithStringRef)

    assert len(vo_fields) == 1
    assert "shipping_address" in vo_fields
    assert embedded_value_object_cls(vo_fields["shipping_address"]) is Address


def test_value_object_fields_on_entity():

    vo_fields = value_object_fields(OrderItem)

    assert len(vo_fields) == 1
    assert "price" in vo_fields
    assert embedded_value_object_cls(vo_fields["price"]) is Balance


def test_value_object_fields_mixed_with_other_fields():

    vo_fields = value_object_fields(ComplexEntity)

    assert len(vo_fields) == 2
    assert embedded_value_object_cls(vo_fields["address"]) is Address
    assert embedded_value_object_cls(vo_fields["balance"]) is Balance
    assert "name" not in vo_fields
    assert "age" not in vo_fields
