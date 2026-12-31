"""Every field constructor refuses the removed `referenced_as` keyword."""

import pytest
from pydantic import BaseModel
from pydantic import Field as PydanticField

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
from protean.fields.base import Field
from protean.utils.reflection import declared_fields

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

ANNOTATION_FUNCTIONS = {"field", "auto", "timestamp"}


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

    assert (
        str(exc.value) == f"{constructor}() got an unexpected keyword argument 'colour'"
    )


@pytest.mark.parametrize("constructor", ["field", "FieldSpec", "ValueObject"])
def test_an_unknown_keyword_before_it_keeps_the_message(constructor):
    with pytest.raises(TypeError) as exc:
        CONSTRUCTORS[constructor](colour="red", referenced_as="full_name")

    assert str(exc.value) == REMOVED


def test_a_timestamp_with_a_default_keeps_the_message():
    with pytest.raises(TypeError) as exc:
        timestamp(on="create", default=1, referenced_as="full_name")

    assert str(exc.value) == REMOVED


def test_a_field_inherited_from_a_pydantic_model_raises():
    class Named(BaseModel):
        name: str = PydanticField(json_schema_extra={"referenced_as": "full_name"})

    with pytest.raises(TypeError) as exc:

        class User(Named, Aggregate):
            pass

    assert str(exc.value) == REMOVED


# The annotation functions build a declaration that takes no new attribute.
@pytest.mark.parametrize("constructor", sorted({*CONSTRUCTORS} - ANNOTATION_FUNCTIONS))
def test_setting_it_on_a_field_raises(constructor):
    built = CONSTRUCTORS[constructor]()

    with pytest.raises(TypeError) as exc:
        built.referenced_as = "full_name"

    assert str(exc.value) == REMOVED


def test_setting_it_on_a_bound_field_raises():
    with pytest.raises(TypeError) as exc:
        declared_fields(Address)["city"].referenced_as = "town"

    assert str(exc.value) == REMOVED


def test_a_field_subclass_that_sets_it_raises():
    class LegacyReference(Reference):
        def __init__(self, to_cls, **options):
            super().__init__(to_cls, **options)
            self.referenced_as = "full_name"

    with pytest.raises(TypeError) as exc:
        LegacyReference("Customer")

    assert str(exc.value) == REMOVED


def test_a_field_subclass_takes_keywords_only():
    class Tag(Field):
        def _cast_to_type(self, value):
            return value

        def as_dict(self, value):
            return value

    assert Tag(description="A label").description == "A label"
    with pytest.raises(TypeError, match="positional argument"):
        Tag("A label")


def test_a_value_object_field_takes_one_positional_argument():
    with pytest.raises(TypeError, match="positional argument"):
        ValueObjectField(Address, "home_address")
