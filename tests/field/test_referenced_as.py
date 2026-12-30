"""Every field constructor refuses the removed `referenced_as` keyword."""

import pytest

from protean import Aggregate, ValueObject
from protean.fields import (
    FieldSpec,
    HasMany,
    HasOne,
    List,
    Reference,
    String,
    ValueObjectList,
    auto,
    field,
    timestamp,
)
from protean.fields import ValueObject as ValueObjectField

REMOVED = (
    "`referenced_as` is removed. Deleting it alone changes the stored name "
    "of the field. To keep the stored name, rename the field on its "
    'database model, such as `name = sa.Column("full_name")` on SQLAlchemy.'
)


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


CONSTRUCTORS = {
    "field": lambda **options: field(max_length=50, **options),
    "auto": lambda **options: auto(**options),
    "timestamp": lambda **options: timestamp(on="create", **options),
    "FieldSpec": lambda **options: FieldSpec(str, **options),
    "String": lambda **options: String(max_length=50, **options),
    "List": lambda **options: List(content_type=str, **options),
    "ValueObject": lambda **options: ValueObjectField(Address, **options),
    "ValueObjectList": lambda **options: ValueObjectList(
        content_type=ValueObjectField(Address), **options
    ),
    "Reference": lambda **options: Reference("Customer", **options),
    "HasOne": lambda **options: HasOne("Customer", **options),
    "HasMany": lambda **options: HasMany("Customer", **options),
}


def test_the_body_of_an_aggregate_raises():
    with pytest.raises(TypeError) as exc:

        class User(Aggregate):
            name: str = field(max_length=50, referenced_as="full_name")

    assert str(exc.value) == REMOVED


def test_the_body_of_a_value_object_raises():
    """Two fields that embed one value object never share a column (#2338)."""
    with pytest.raises(TypeError) as exc:

        class Money(ValueObject):
            amount: float = field(referenced_as="amt")

    assert str(exc.value) == REMOVED


@pytest.mark.parametrize("value", ["full_name", None])
@pytest.mark.parametrize("constructor", CONSTRUCTORS)
def test_each_constructor_raises_the_same_message(constructor, value):
    with pytest.raises(TypeError) as exc:
        CONSTRUCTORS[constructor](referenced_as=value)

    assert str(exc.value) == REMOVED


@pytest.mark.parametrize("constructor", ["field", "FieldSpec", "ValueObject"])
def test_an_unknown_keyword_is_named(constructor):
    with pytest.raises(TypeError) as exc:
        CONSTRUCTORS[constructor](colour="red")

    assert str(exc.value).endswith("got an unexpected keyword argument 'colour'")


def test_field_names_itself_for_an_unknown_keyword():
    with pytest.raises(TypeError) as exc:
        field(colour="red")

    assert str(exc.value) == "field() got an unexpected keyword argument 'colour'"


def test_a_value_object_field_takes_one_positional_argument():
    with pytest.raises(TypeError, match="positional argument"):
        ValueObjectField(Address, "home_address")
