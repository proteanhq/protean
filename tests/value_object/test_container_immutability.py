"""A value object's list, dict and set field values refuse every in-place change."""

import copy
import heapq
import operator
import pickle
from collections import OrderedDict
from typing import Any

import pytest

from protean import Aggregate, Event, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from tests.support.read_only_containers import (
    DICT_VALUE,
    FIELD_CHANGES,
    LIST_VALUE,
    SET_VALUE,
    assert_change_refused,
)

MESSAGE = "Value Objects are immutable and cannot be modified once created"


class Palette(ValueObject):
    tags: list[str] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    labels: set[str] = field(default_factory=set)


class Swatch(ValueObject):
    colors: list[str] = field(max_length=2)


class Settings(ValueObject):
    prefs: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)


class Layout(ValueObject):
    cells = FieldSpec(list[Any], default=list)


class Board(Aggregate):
    cells = FieldSpec(list[Any], default=list)


class Person(Aggregate):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


class PrefsChanged(Event, part_of=Person):
    prefs: dict[str, Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Palette)
    test_domain.register(Swatch)
    test_domain.register(Settings)
    test_domain.register(Layout)
    test_domain.register(Board)
    test_domain.register(Person)
    test_domain.register(PrefsChanged)
    test_domain.init(traverse=False)


def _palette() -> Palette:
    return Palette(tags=list(LIST_VALUE), attrs=dict(DICT_VALUE), labels=set(SET_VALUE))


@pytest.mark.parametrize("field_name, change_name, change", FIELD_CHANGES)
def test_an_in_place_change_raises_as_assignment_does(field_name, change_name, change):
    assert_change_refused(_palette(), field_name, change)


def _tags_iadd(palette: Palette) -> None:
    palette.tags += ["x"]


def _tags_imul(palette: Palette) -> None:
    palette.tags *= 2


def _attrs_ior(palette: Palette) -> None:
    palette.attrs |= {"c": 3}


def _labels_ior(palette: Palette) -> None:
    palette.labels |= {"c"}


def _labels_isub(palette: Palette) -> None:
    palette.labels -= {"a"}


@pytest.mark.parametrize(
    "change", [_tags_iadd, _tags_imul, _attrs_ior, _labels_ior, _labels_isub]
)
def test_an_augmented_assignment_through_the_value_object_raises(change):
    palette = _palette()

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        change(palette)

    assert (palette.tags, palette.attrs, palette.labels) == (
        LIST_VALUE,
        DICT_VALUE,
        SET_VALUE,
    )


def test_an_append_cannot_grow_a_list_past_its_max_length():
    swatch = Swatch(colors=["red"])

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        swatch.colors.append("blue")

    assert swatch.colors == ["red"]


class TestNestedValues:
    def test_a_nested_list_in_a_dict_refuses_a_change(self):
        settings = Settings(prefs={"email": {"days": ["mon"]}})

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            settings.prefs["email"]["days"].append("tue")

        assert settings.prefs == {"email": {"days": ["mon"]}}

    def test_a_nested_dict_in_a_dict_refuses_a_change(self):
        settings = Settings(prefs={"email": {"daily": False}})

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            settings.prefs["email"]["daily"] = True

        assert settings.prefs == {"email": {"daily": False}}

    def test_a_dict_in_a_list_refuses_a_change(self):
        settings = Settings(rows=[{"n": 1}])

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            settings.rows[0]["n"] = 2

        assert settings.rows == [{"n": 1}]

    def test_a_set_in_an_untyped_list_refuses_a_change(self):
        layout = Layout(cells=[{"a"}])

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            layout.cells[0].add("b")

        assert layout.cells == [{"a"}]

    def test_an_untyped_list_stores_a_tuple_and_an_ordered_dict_as_they_are(self):
        pair = (["a"],)
        ordered = OrderedDict(a=1)

        layout = Layout(cells=[pair, ordered])
        layout.cells[0][0].append("b")
        layout.cells[1]["b"] = 2

        assert layout.cells[0] is pair
        assert layout.cells[1] is ordered
        assert layout.cells == [(["a", "b"],), {"a": 1, "b": 2}]

    def test_a_list_from_another_value_object_stays_read_only_in_a_tuple(self):
        palette = _palette()

        board = Board(cells=[(palette.tags,)])

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            board.cells[0][0].append("x")
        assert palette.tags == LIST_VALUE

    def test_a_list_that_appears_twice_is_copied_once(self):
        days = ["mon"]

        settings = Settings(prefs={"email": days, "sms": days})

        assert settings.prefs["email"] is settings.prefs["sms"]
        assert settings.prefs["email"] is not days

    def test_a_dict_passed_in_stays_the_callers(self):
        prefs = {"email": {"daily": False}}
        settings = Settings(prefs=prefs)

        prefs["email"]["daily"] = True
        prefs["sms"] = {}

        assert settings.prefs == {"email": {"daily": False}}


class TestAssignmentToAnAggregate:
    def test_a_nested_dict_changes_on_the_aggregate_only(self):
        settings = Settings(prefs={"email": {"daily": False}})
        person = Person()

        person.prefs = settings.prefs
        person.prefs["email"]["daily"] = True

        assert person.prefs == {"email": {"daily": True}}
        assert settings.prefs == {"email": {"daily": False}}

    def test_a_list_and_a_set_stay_changeable_on_the_aggregate(self):
        palette = _palette()
        person = Person()

        person.tags = palette.tags
        person.labels = palette.labels
        person.tags.append("x")
        person.labels.add("x")

        assert person.tags == ["a", "b", "x"]
        assert person.labels == {"a", "b", "x"}
        assert palette.tags == LIST_VALUE
        assert palette.labels == SET_VALUE


class TestReadsMatchTheBuiltIns:
    def test_the_values_are_instances_of_the_built_ins(self):
        palette = _palette()

        assert isinstance(palette.tags, list)
        assert isinstance(palette.attrs, dict)
        assert isinstance(palette.labels, set)

    def test_reads_iteration_and_comparison_match_the_built_ins(self):
        palette = _palette()

        assert palette.tags == LIST_VALUE
        assert palette.attrs == DICT_VALUE
        assert palette.labels == SET_VALUE
        assert list(palette.tags) == LIST_VALUE
        assert sorted(palette.labels) == ["a", "b"]
        assert palette.attrs["a"] == 1
        assert palette.tags[0:1] == ["a"]

    def test_to_dict_returns_built_ins(self):
        result = _palette().to_dict()

        assert result == {
            "tags": ["a", "b"],
            "attrs": {"a": 1, "b": 2},
            "labels": ["a", "b"],
        }
        assert type(result["tags"]) is list
        assert type(result["attrs"]) is dict

    def test_the_text_of_each_value_matches_the_built_in(self):
        palette = Palette(tags=["a"], attrs={"a": 1}, labels={"a"})

        assert str(palette.tags) == "['a']"
        assert str(palette.attrs) == "{'a': 1}"
        assert str(palette.labels) == "{'a'}"

    def test_fromkeys_on_a_dict_value_returns_a_changeable_built_in(self):
        result = _palette().attrs.fromkeys(["x"], 1)
        result["y"] = 2

        assert type(result) is dict
        assert result == {"x": 1, "y": 2}

    def test_operators_return_changeable_built_ins(self):
        palette = _palette()

        joined = operator.add(palette.tags, ["x"])
        merged = palette.attrs | {"c": 3}
        union = palette.labels | {"c"}
        joined.append("y")
        merged["d"] = 4
        union.add("d")

        assert (type(joined), type(merged), type(union)) == (list, dict, set)
        assert palette.tags == LIST_VALUE

    @pytest.mark.parametrize("make_copy", [copy.copy, copy.deepcopy, list])
    def test_a_copy_of_a_list_is_a_changeable_built_in(self, make_copy):
        palette = _palette()

        copied = make_copy(palette.tags)
        copied.append("x")

        assert type(copied) is list
        assert copied == ["a", "b", "x"]
        assert palette.tags == LIST_VALUE

    @pytest.mark.parametrize("make_copy", [copy.copy, copy.deepcopy, dict])
    def test_a_copy_of_a_dict_is_a_changeable_built_in(self, make_copy):
        palette = _palette()

        copied = make_copy(palette.attrs)
        copied["c"] = 3

        assert type(copied) is dict
        assert palette.attrs == DICT_VALUE

    @pytest.mark.parametrize("make_copy", [copy.copy, copy.deepcopy, set])
    def test_a_copy_of_a_set_is_a_changeable_built_in(self, make_copy):
        palette = _palette()

        copied = make_copy(palette.labels)
        copied.add("c")

        assert type(copied) is set
        assert palette.labels == SET_VALUE

    def test_a_deep_copy_of_a_nested_value_is_changeable_at_every_depth(self):
        settings = Settings(prefs={"email": {"days": ["mon"]}})

        copied = copy.deepcopy(settings.prefs)
        copied["email"]["days"].append("tue")

        assert copied == {"email": {"days": ["mon", "tue"]}}
        assert settings.prefs == {"email": {"days": ["mon"]}}


class TestCopiesOfTheValueObject:
    @pytest.mark.parametrize(
        "make_copy",
        [
            copy.copy,
            copy.deepcopy,
            lambda vo: vo.model_copy(),
            lambda vo: vo.model_copy(deep=True),
            lambda vo: pickle.loads(pickle.dumps(vo)),
        ],
        ids=["copy", "deepcopy", "model_copy", "model_copy-deep", "pickle"],
    )
    def test_a_copy_compares_equal_and_refuses_changes(self, make_copy):
        palette = _palette()
        settings = Settings(prefs={"email": {"days": ["mon"]}})

        palette_copy = make_copy(palette)
        settings_copy = make_copy(settings)

        assert palette_copy == palette
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            palette_copy.tags.append("x")
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            palette_copy.labels.add("x")
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            settings_copy.prefs["email"]["days"].append("tue")
        assert settings_copy.prefs == {"email": {"days": ["mon"]}}

    @pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
    def test_a_pickle_names_the_built_ins_and_loads_read_only(self, protocol):
        palette = _palette()

        pickled = pickle.dumps(palette, protocol)
        loaded = pickle.loads(pickled)

        assert b"protean.fields" not in pickled
        assert loaded == palette
        for name, value in vars(loaded).items():
            assert type(value) is type(getattr(palette, name))
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            loaded.attrs["c"] = 3

    def test_a_list_that_contains_itself_pickles(self):
        cells: list[Any] = []
        cells.append(cells)

        loaded = pickle.loads(pickle.dumps(Layout(cells=cells)))

        assert loaded.cells[0] is loaded.cells[0][0]

    def test_a_deep_copy_takes_as_many_levels_as_a_built_in_list(self):
        cells: list[Any] = ["deepest"]
        for _ in range(400):
            cells = [cells]

        copied = copy.deepcopy(Layout(cells=cells))

        innermost = copied.cells
        for _ in range(400):
            innermost = innermost[0]
        assert innermost == ["deepest"]

    @pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
    def test_an_updated_value_from_model_copy_refuses_changes(self, deep):
        settings = Settings(prefs={"a": 1})

        updated = settings.model_copy(
            update={"prefs": {"email": {"daily": False}}}, deep=deep
        )

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            updated.prefs["email"]["daily"] = True
        assert updated.prefs == {"email": {"daily": False}}

    def test_model_construct_builds_a_value_object_that_refuses_changes(self):
        palette = Palette.model_construct(tags=["a"])

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            palette.tags.append("x")
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            palette.tags = []
        assert palette.tags == ["a"]

    def test_replace_builds_a_value_object_that_refuses_changes(self):
        palette = _palette()

        replaced = palette.replace(tags=["z"])

        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            replaced.tags.append("x")
        assert replaced.attrs == DICT_VALUE

    def test_a_value_object_built_from_anothers_field_holds_its_own_value(self):
        palette = _palette()

        other = Palette(tags=palette.tags, attrs=palette.attrs, labels=palette.labels)

        assert other == palette
        with pytest.raises(IncorrectUsageError, match=MESSAGE):
            other.attrs["c"] = 3


@pytest.mark.parametrize("field_name", ["tags", "attrs", "labels"])
def test_a_container_value_is_unhashable_as_the_built_in_is(field_name):
    with pytest.raises(TypeError, match="unhashable"):
        hash(getattr(_palette(), field_name))


@pytest.mark.parametrize(
    "field_name, items",
    [("tags", ["z"]), ("attrs", {"z": 1}), ("labels", {"z"})],
)
def test_a_second_init_call_on_a_value_raises(field_name, items):
    palette = _palette()
    value = getattr(palette, field_name)

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        value.__init__(items, "another message")

    assert palette == _palette()


def test_a_heapq_function_still_changes_a_list():
    swatch = Swatch(colors=["b"])

    heapq.heappush(swatch.colors, "a")

    assert swatch.colors == ["a", "b"]


def test_a_value_taken_from_an_event_raises_the_value_objects_message():
    event = PrefsChanged(prefs={"email": {"days": ["mon"]}})

    settings = Settings(prefs={"email": event.prefs["email"]})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        settings.prefs["email"]["days"].append("tue")
    with pytest.raises(IncorrectUsageError, match="Event/Command Objects"):
        event.prefs["email"]["days"].append("tue")


def test_the_issue_reproduction_raises_on_each_in_place_change():
    swatch = Swatch(colors=["red"])
    settings = Settings(prefs={})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        swatch.colors.append("blue")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        swatch.colors.append("green")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        settings.prefs["k"] = 1

    assert swatch.colors == ["red"]
    assert settings.prefs == {}
