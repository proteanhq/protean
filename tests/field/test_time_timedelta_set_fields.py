"""A ``set[T]`` field is stored as a list of its items, in the form a ``list[T]`` field stores them."""

import enum
import math
import uuid

from protean import Aggregate
from protean.fields import field
from protean.fields.resolved import _sorted_items, serialize_custom_value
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
    weights: set[float] = field(default_factory=set)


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

    def test_equal_sets_added_in_another_order_give_one_list(self):
        # 1 and 9 share a hash slot in a small set, so the set iterates them in
        # the order they were added.
        first, second = set(), set()
        for number in (1, 9):
            first.add(number)
        for number in (9, 1):
            second.add(number)
        assert list(first) != list(second)

        assert stored("counts", first) == stored("counts", second) == [1, 9]

    def test_a_negative_zero_is_stored_as_zero(self):
        (item,) = stored("weights", {-0.0})

        assert math.copysign(1, item) == 1

    def test_items_that_do_not_compare_are_sorted_by_repr(self):
        assert _sorted_items([1, "a"]) == _sorted_items(["a", 1]) == ["a", 1]

    def test_a_list_field_keeps_its_list(self):
        assert stored("names", ["b", "a"]) == ["b", "a"]


class TestContentType:
    def test_a_set_gives_its_item_type(self):
        assert attributes(Palette)["counts"].content_type is int

    def test_an_optional_set_gives_its_item_type(self):
        assert attributes(Palette)["optional_counts"].content_type is int
