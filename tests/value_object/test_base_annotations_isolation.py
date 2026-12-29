# Before Python 3.14, once any code reads ``ModelMetaclass.__annotations__``, the
# metaclass holds a plain dict under that name. On a model class with no
# annotations of its own, ``cls.__annotations__`` then returns the parent's dict
# through the MRO. Field resolution has to read only the class's own annotations.
# Otherwise Protean writes a nested value object declared in assignment style into
# ``BaseValueObject``, and every later value object inherits the field.

import inspect
from collections.abc import Iterator

import pytest
from pydantic._internal._model_construction import ModelMetaclass

from protean import ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import declared_fields

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def metaclass_annotations_read() -> Iterator[None]:
    had_own = "__annotations__" in ModelMetaclass.__dict__
    ModelMetaclass.__annotations__
    yield
    if not had_own:
        del ModelMetaclass.__annotations__


class Coordinates(ValueObject):
    latitude: float
    longitude: float


@pytest.mark.usefixtures("metaclass_annotations_read")
class TestBaseValueObjectAnnotationsStayClean:
    def test_assignment_style_nested_value_object_does_not_reach_the_base(self):
        base_annotations = inspect.get_annotations(ValueObject)

        class Location(ValueObject):
            city = String(max_length=50)
            coordinates = ValueObjectField(Coordinates)

        assert "coordinates" in declared_fields(Location)
        assert inspect.get_annotations(ValueObject) == base_annotations

    def test_later_value_object_has_only_its_own_fields(self):
        class Location(ValueObject):
            city = String(max_length=50)
            coordinates = ValueObjectField(Coordinates)

        class Tag(ValueObject):
            label: str | None = None

        assert set(declared_fields(Tag)) == {"label"}
        assert Tag(label="x").to_dict() == {"label": "x"}
