"""A ``set[T]`` field is stored as a list of its items, in the form a ``list[T]`` field stores them."""

import enum
import uuid

from protean import Aggregate
from protean.fields import field
from protean.fields.resolved import serialize_custom_value
from protean.utils.reflection import attributes


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Palette(Aggregate):
    colors: set[Color] = field(default_factory=set)
    refs: set[uuid.UUID] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    optional_counts: set[int] | None = None
    names: list[str] = field(default_factory=list)


def stored(attribute, value):
    return serialize_custom_value(attributes(Palette)[attribute], value)


class TestStoredForm:
    def test_a_set_is_stored_as_a_list(self):
        result = stored("counts", {1, 2, 3})

        assert type(result) is list
        assert sorted(result) == [1, 2, 3]

    def test_a_frozenset_is_stored_as_a_list(self):
        result = stored("counts", frozenset({4, 5}))

        assert type(result) is list
        assert sorted(result) == [4, 5]

    def test_each_enum_member_is_stored_as_its_value(self):
        assert sorted(stored("colors", {Color.RED, Color.BLUE})) == ["blue", "red"]

    def test_each_uuid_is_stored_as_its_text(self):
        ref = uuid.uuid4()

        assert stored("refs", {ref}) == [str(ref)]

    def test_an_uppercase_uuid_filter_value_is_canonical(self):
        ref = uuid.uuid4()

        assert stored("refs", {str(ref).upper()}) == [str(ref)]

    def test_a_list_field_keeps_its_list(self):
        assert stored("names", ["b", "a"]) == ["b", "a"]


class TestContentType:
    def test_a_set_gives_its_item_type(self):
        assert attributes(Palette)["counts"].content_type is int

    def test_an_optional_set_gives_its_item_type(self):
        assert attributes(Palette)["optional_counts"].content_type is int
