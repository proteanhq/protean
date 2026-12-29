import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError


class Foo(ValueObject):
    bar: str | None = None
    qux: str | None = None


class Address(ValueObject):
    unit_no: str | None = None
    street_no: str
    street_name: str
    province: str | None = None
    country: str
    zipcode: str


class Foobar(Aggregate):
    baz: str
    foo: Foo | None = None


class FoobarWithRequiredFoo(Aggregate):
    baz: str
    foo: Foo


class User(Aggregate):
    name: str
    address: Address | None = None


class UserWithRequiredAddress(Aggregate):
    name: str
    address: Address


def test_that_a_vo_can_be_declared_optional(test_domain):
    test_domain.register(Foobar)

    try:
        Foobar(baz="baz")
    except ValidationError:
        pytest.fail("Incorrect validation on Value Object marked optional")


def test_that_a_vo_can_be_declared_mandatory(test_domain):
    test_domain.register(FoobarWithRequiredFoo)

    with pytest.raises(ValidationError):
        FoobarWithRequiredFoo(baz="baz")


def test_that_a_vo_can_have_mandatory_fields_but_declared_optional(test_domain):
    test_domain.register(User)

    try:
        User(name="John Doe")
    except ValidationError:
        pytest.fail("Incorrect validation on Value Object marked optional")


def test_that_a_vo_can_have_mandatory_fields_and_can_be_declared_mandatory(test_domain):
    test_domain.register(UserWithRequiredAddress)

    with pytest.raises(ValidationError):
        UserWithRequiredAddress(name="John Doe")
