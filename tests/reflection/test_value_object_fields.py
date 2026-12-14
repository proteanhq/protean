import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, Integer, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import value_object_fields


class Address(ValueObject):
    street: String(max_length=100)
    city: String(max_length=50)
    postal_code: String(max_length=10)


class Balance(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, default="USD")


class User(Aggregate):
    name: String(max_length=50, required=True)
    age: Integer()
    address = ValueObjectField(Address)


class Account(Aggregate):
    email: String(max_length=255, required=True)
    balance = ValueObjectField(Balance)
    primary_address = ValueObjectField(Address)


class PersonWithoutValueObjects(Aggregate):
    name: String(max_length=50, required=True)
    age: Integer()


class ProductWithStringRef(Aggregate):
    name: String(max_length=100)
    shipping_address = ValueObjectField("Address")


class OrderItem(Entity):
    name: String(max_length=100)
    price = ValueObjectField(Balance)


class ComplexEntity(Aggregate):
    name: String(max_length=100)
    age: Integer()
    address = ValueObjectField(Address)
    balance = ValueObjectField(Balance)


def test_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert isinstance(vo_fields["address"], ValueObjectField)


def test_value_object_fields_multiple_value_objects():
    vo_fields = value_object_fields(Account)

    assert len(vo_fields) == 2
    assert "balance" in vo_fields
    assert "primary_address" in vo_fields
    assert all(isinstance(field, ValueObjectField) for field in vo_fields.values())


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
    assert isinstance(vo_fields["address"], ValueObjectField)


def test_value_object_fields_excludes_non_value_object_fields():
    vo_fields = value_object_fields(User)

    assert len(vo_fields) == 1
    assert "address" in vo_fields
    assert "name" not in vo_fields
    assert "age" not in vo_fields
    assert isinstance(vo_fields["address"], ValueObjectField)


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
    assert isinstance(vo_fields["shipping_address"], ValueObjectField)


def test_value_object_fields_on_entity():

    vo_fields = value_object_fields(OrderItem)

    assert len(vo_fields) == 1
    assert "price" in vo_fields
    assert isinstance(vo_fields["price"], ValueObjectField)


def test_value_object_fields_mixed_with_other_fields():

    vo_fields = value_object_fields(ComplexEntity)

    assert len(vo_fields) == 2
    assert "address" in vo_fields
    assert "balance" in vo_fields
    assert "name" not in vo_fields
    assert "age" not in vo_fields
    assert all(isinstance(field, ValueObjectField) for field in vo_fields.values())
