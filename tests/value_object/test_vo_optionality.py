import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Foo(ValueObject):
    bar: String()
    qux: String()


class Address(ValueObject):
    unit_no: String()
    street_no: String(required=True)
    street_name: String(required=True)
    province: String()
    country: String(required=True)
    zipcode: String(required=True)


def test_that_a_vo_can_be_declared_optional(test_domain):
    class Foobar(Aggregate):
        baz: String(required=True)
        foo = ValueObjectField(Foo)

    test_domain.register(Foobar)

    try:
        Foobar(baz="baz")
    except ValidationError:
        pytest.fail("Incorrect validation on Value Object marked optional")


def test_that_a_vo_can_be_declared_mandatory(test_domain):
    class Foobar(Aggregate):
        baz: String(required=True)
        foo = ValueObjectField(Foo, required=True)

    test_domain.register(Foobar)

    with pytest.raises(ValidationError):
        Foobar(baz="baz")


def test_that_a_vo_can_have_mandatory_fields_but_declared_optional(test_domain):
    class User(Aggregate):
        name: String(required=True)
        address = ValueObjectField(Address)

    test_domain.register(User)

    try:
        User(name="John Doe")
    except ValidationError:
        pytest.fail("Incorrect validation on Value Object marked optional")


def test_that_a_vo_can_have_mandatory_fields_and_can_be_declared_mandatory(test_domain):
    class User(Aggregate):
        name: String(required=True)
        address = ValueObjectField(Address, required=True)

    test_domain.register(User)

    with pytest.raises(ValidationError):
        User(name="John Doe")
