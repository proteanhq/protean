import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, Integer, String, ValueObject
from protean.utils.reflection import value_object_fields


class Address(BaseValueObject):
    street: String(max_length=100)
    city: String(max_length=50)
    postal_code: String(max_length=10)


class Balance(BaseValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, default="USD")


class User(BaseAggregate):
    name: String(max_length=50, required=True)
    age: Integer()
    address = ValueObject(Address)


class Account(BaseAggregate):
    email: String(max_length=255, required=True)
    balance = ValueObject(Balance)
    primary_address = ValueObject(Address)


class PersonWithoutValueObjects(BaseAggregate):
    name: String(max_length=50, required=True)
    age: Integer()


def test_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert isinstance(vo_fields["address"], ValueObject)


def test_value_object_fields_multiple_value_objects():
    vo_fields = value_object_fields(Account)

    assert len(vo_fields) == 2
    assert "balance" in vo_fields
    assert "primary_address" in vo_fields
    assert all(isinstance(field, ValueObject) for field in vo_fields.values())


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
    assert isinstance(vo_fields["address"], ValueObject)


def test_value_object_fields_excludes_non_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert "name" not in vo_fields
    assert "age" not in vo_fields
    assert isinstance(vo_fields["address"], ValueObject)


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
    class ProductWithStringRef(BaseAggregate):
        name: String(max_length=100)
        shipping_address = ValueObject("Address")

    vo_fields = value_object_fields(ProductWithStringRef)

    assert len(vo_fields) == 1
    assert "shipping_address" in vo_fields
    assert isinstance(vo_fields["shipping_address"], ValueObject)


def test_value_object_fields_on_entity():
    class OrderItem(BaseEntity):
        name: String(max_length=100)
        price = ValueObject(Balance)

    vo_fields = value_object_fields(OrderItem)

    assert len(vo_fields) == 1
    assert "price" in vo_fields
    assert isinstance(vo_fields["price"], ValueObject)


def test_value_object_fields_mixed_with_other_fields():
    class ComplexEntity(BaseAggregate):
        name: String(max_length=100)
        age: Integer()
        address = ValueObject(Address)
        balance = ValueObject(Balance)

    vo_fields = value_object_fields(ComplexEntity)

    assert len(vo_fields) == 2
    assert "address" in vo_fields
    assert "balance" in vo_fields
    assert "name" not in vo_fields
    assert "age" not in vo_fields
    assert all(isinstance(field, ValueObject) for field in vo_fields.values())
