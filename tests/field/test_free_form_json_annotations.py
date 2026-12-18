"""A free-form JSON annotation accepts only JSON content, as ``Dict()`` does.

The forms are ``dict[str, Any]``, ``list[Any]``, ``list[dict[str, Any]]`` and
``dict[str, Any] | list[Any]``, each with or without ``| None``. A value the
field cannot store as JSON, inside the value, raises ``ValidationError`` keyed
on the field name, on build and on assignment, with the message ``Dict()`` gives
for the same content.
"""

import functools
import sys
import typing
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Any, Optional, Union

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.exceptions import ValidationError
from protean.fields import Dict, Identifier, field
from protean.fields.spec import _require_json_content, _require_json_content_each
from protean.utils.mixins import handle

from .deferred_free_form_json import DeferredItem, Receipt


class Size(IntEnum):
    SMALL = 1


class Colour(StrEnum):
    RED = "red"


class Reference(Aggregate):
    attributes = Dict()


class BareForms(Aggregate):
    meta: dict[str, Any]
    items: list[Any]
    rows: list[dict[str, Any]]
    payload: dict[str, Any] | list[Any]


class OptionalForms(Aggregate):
    meta: dict[str, Any] | None = None
    items: list[Any] | None = None
    rows: list[dict[str, Any]] | None = None
    payload: dict[str, Any] | list[Any] | None = None


class FactoryForms(Aggregate):
    meta: dict[str, Any] = field(default_factory=dict)
    items: list[Any] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)


class OptionalFactoryForms(Aggregate):
    meta: dict[str, Any] | None = field(default_factory=dict)
    items: list[Any] | None = field(default_factory=list)
    rows: list[dict[str, Any]] | None = field(default_factory=list)
    payload: dict[str, Any] | list[Any] | None = field(default_factory=dict)


class TypingSpellings(Aggregate):
    meta: Optional[dict[str, Any]] = field(default_factory=dict)  # noqa: UP045 - the typing spelling is the case under test
    either: Union[list[Any], dict[str, Any]] = field(default_factory=list)  # noqa: UP007 - the typing spelling is the case under test
    reversed_either: list[Any] | dict[str, Any] | None = None
    typing_dict: typing.Dict[str, Any] | None = None  # noqa: UP006 - the typing spelling is the case under test
    typing_list: typing.List[Any] | None = None  # noqa: UP006 - the typing spelling is the case under test
    typing_rows: list[typing.Dict[str, Any]] | None = None  # noqa: UP006 - the typing spelling is the case under test
    typing_optional: Optional[typing.Dict[str, Any]] = None  # noqa: UP006, UP045 - the typing spelling is the case under test
    typing_union: Union[typing.Dict[str, Any], typing.List[Any]] | None = None  # noqa: UP006, UP007 - the typing spelling is the case under test


class QuotedSpellings(Aggregate):
    meta: dict[str, "Any"] | None = None
    typing_dict: typing.Dict[str, "Any"] | None = None  # noqa: UP006 - the typing spelling is the case under test
    declared: dict[str, "Any"] = field(default_factory=dict)
    rows: list["dict[str, Any]"] | None = None


class OtherTypes(Aggregate):
    prices: dict[str, Decimal] = field(default_factory=dict)
    moments: list[datetime] = field(default_factory=list)
    _cache: dict[str, Any] | None = None


class DictDeclared(Aggregate):
    attributes: dict[str, Any] = Dict()


class ChildForms(OptionalForms):
    note: str | None = None


class Item(Entity, part_of=BareForms):
    meta: dict[str, Any]


class Detail(ValueObject):
    meta: dict[str, Any]


class Place(Command, part_of=BareForms):
    meta: dict[str, Any]


class Placed(Event, part_of=BareForms):
    meta: dict[str, Any]


class Board(Projection):
    board_id: Identifier(identifier=True)
    meta: dict[str, Any]


class FindBoards(Query, part_of=Board):
    meta: dict[str, Any]


class Placing(ProcessManager, stream_categories=["test::bare_forms"]):
    order_id: Identifier()
    meta: dict[str, Any] | None = None

    @handle(Placed, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


# The same kinds declared with ``field()``, which builds a spec.
class FieldItem(Entity, part_of=BareForms):
    meta: dict[str, Any] = field(default_factory=dict)


class FieldDetail(ValueObject):
    meta: dict[str, Any] = field(default_factory=dict)


class FieldPlace(Command, part_of=BareForms):
    meta: dict[str, Any] = field(default_factory=dict)


class FieldPlaced(Event, part_of=BareForms):
    meta: dict[str, Any] = field(default_factory=dict)


class FieldBoard(Projection):
    board_id: Identifier(identifier=True)
    meta: dict[str, Any] = field(default_factory=dict)


class FindFieldBoards(Query, part_of=FieldBoard):
    meta: dict[str, Any] = field(default_factory=dict)


class FieldPlacing(ProcessManager, stream_categories=["test::bare_forms"]):
    order_id: Identifier()
    meta: dict[str, Any] = field(default_factory=dict)

    @handle(FieldPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Reference,
        BareForms,
        OptionalForms,
        FactoryForms,
        OptionalFactoryForms,
        TypingSpellings,
        QuotedSpellings,
        OtherTypes,
        DictDeclared,
        ChildForms,
        Item,
        Detail,
        Place,
        Placed,
        Board,
        FindBoards,
        Placing,
        FieldItem,
        FieldDetail,
        FieldPlace,
        FieldPlaced,
        FieldBoard,
        FindFieldBoards,
        FieldPlacing,
        Receipt,
        DeferredItem,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


ELEMENTS = [
    pytest.param(BareForms, id="bare"),
    pytest.param(OptionalForms, id="bare_optional"),
    pytest.param(FactoryForms, id="field"),
    pytest.param(OptionalFactoryForms, id="field_optional"),
]


def _good() -> dict[str, Any]:
    return {
        "meta": {"ok": 1},
        "items": [1],
        "rows": [{"ok": 1}],
        "payload": {"ok": 1},
    }


# Each form puts the bad value where its ``Dict()`` counterpart would meet it.
WRAPS = {
    "meta": lambda bad: {"ok": 1, "placed": bad},
    "items": lambda bad: [1, bad],
    "rows": lambda bad: [{"ok": 1}, {"placed": bad}],
    "payload": lambda bad: {"ok": 1, "placed": bad},
}


def _self_containing() -> dict[str, Any]:
    loop: dict[str, Any] = {}
    loop["self"] = loop
    return loop


BAD_VALUES = [
    pytest.param(lambda: datetime(2026, 1, 1), id="datetime"),
    pytest.param(lambda: Decimal("9.99"), id="decimal"),
    pytest.param(lambda: {"red"}, id="set"),
    pytest.param(lambda: ("red", "blue"), id="tuple"),
    pytest.param(lambda: float("nan"), id="nan"),
    pytest.param(lambda: {1: "first"}, id="non_str_key"),
    pytest.param(lambda: Size.SMALL, id="int_enum"),
    pytest.param(lambda: Colour.RED, id="str_enum"),
    pytest.param(_self_containing, id="contains_itself"),
    pytest.param(lambda: 10 ** sys.get_int_max_str_digits(), id="long_int"),
]


def _dict_messages(content: Any) -> list[str]:
    """Return the messages a ``Dict()`` field gives for ``content``."""
    with pytest.raises(ValidationError) as exc_info:
        Reference(attributes=content)
    messages = exc_info.value.messages["attributes"]
    assert messages, "Expected a Dict() message"
    return messages


@pytest.mark.parametrize("make_bad", BAD_VALUES)
@pytest.mark.parametrize("form", list(WRAPS))
@pytest.mark.parametrize("element", ELEMENTS)
class TestNonJsonContentIsRejected:
    def test_on_build(self, element, form, make_bad):
        content = WRAPS[form](make_bad())

        with pytest.raises(ValidationError) as exc_info:
            element(**{**_good(), form: content})

        assert exc_info.value.messages == {form: _dict_messages(content)}

    def test_on_assignment(self, element, form, make_bad):
        content = WRAPS[form](make_bad())
        instance = element(**_good())

        with pytest.raises(ValidationError) as exc_info:
            setattr(instance, form, content)

        assert exc_info.value.messages == {form: _dict_messages(content)}
        assert getattr(instance, form) == _good()[form]


class TestErrorMessage:
    def test_dict_form_names_the_key(self):
        with pytest.raises(ValidationError) as exc_info:
            BareForms(**{**_good(), "meta": {"placed": datetime.now()}})

        assert exc_info.value.messages == {
            "meta": ["Value at 'placed' is of type datetime, which is not a JSON type"]
        }

    def test_list_form_names_the_index(self):
        with pytest.raises(ValidationError) as exc_info:
            BareForms(**{**_good(), "items": [datetime.now()]})

        assert exc_info.value.messages == {
            "items": ["Value at '[0]' is of type datetime, which is not a JSON type"]
        }

    def test_list_of_dicts_form_names_the_index_and_key(self):
        with pytest.raises(ValidationError) as exc_info:
            BareForms(**{**_good(), "rows": [{"placed": datetime.now()}]})

        assert exc_info.value.messages == {
            "rows": [
                "Value at '[0].placed' is of type datetime, which is not a JSON type"
            ]
        }

    @pytest.mark.parametrize(
        "payload, path",
        [({"placed": datetime(2026, 1, 1)}, "placed"), ([datetime(2026, 1, 1)], "[0]")],
    )
    def test_union_form_checks_an_object_and_an_array(self, payload, path):
        with pytest.raises(ValidationError) as exc_info:
            BareForms(**{**_good(), "payload": payload})

        assert exc_info.value.messages == {
            "payload": [
                f"Value at '{path}' is of type datetime, which is not a JSON type"
            ]
        }

    def test_dict_and_annotation_give_equal_messages(self):
        class Both(Aggregate):
            attributes = Dict()
            meta: dict[str, Any] = field(default_factory=dict)

        bad = {"ok": 1, "placed": Decimal("1.5")}

        with pytest.raises(ValidationError) as exc_info:
            Both(attributes=bad, meta=bad)

        messages = exc_info.value.messages
        assert messages["attributes"] == [
            "Value at 'placed' is of type Decimal, which is not a JSON type"
        ]
        assert messages["meta"] == messages["attributes"]


class TestWholeValue:
    @pytest.mark.parametrize("element", ELEMENTS)
    def test_union_rejects_a_top_level_tuple(self, element):
        with pytest.raises(ValidationError) as exc_info:
            element(**{**_good(), "payload": (1, 2)})

        assert exc_info.value.messages == {
            "payload": [
                "Value at the top level is of type tuple, which is not a JSON type"
            ]
        }

    @pytest.mark.parametrize("element", ELEMENTS)
    def test_list_accepts_a_tuple_as_a_list(self, element):
        instance = element(**{**_good(), "items": (1, "a")})

        assert instance.items == [1, "a"]

    @pytest.mark.parametrize("element", ELEMENTS)
    def test_list_accepts_a_generator_as_a_list(self, element):
        instance = element(**{**_good(), "items": (item for item in (1, "a"))})

        assert instance.items == [1, "a"]

    @pytest.mark.parametrize("element", ELEMENTS)
    def test_union_rejects_a_top_level_set(self, element):
        with pytest.raises(ValidationError) as exc_info:
            element(**{**_good(), "payload": {1, 2}})

        assert exc_info.value.messages == {
            "payload": [
                "Value at the top level is of type set, which is not a JSON type"
            ]
        }

    def test_list_of_dicts_refuses_an_item_that_is_not_an_object(self):
        with pytest.raises(ValidationError) as exc_info:
            BareForms(**{**_good(), "rows": [1]})

        assert list(exc_info.value.messages) == ["rows"]
        assert "valid dictionary" in exc_info.value.messages["rows"][0]


class TestNone:
    @pytest.mark.parametrize("element", [OptionalForms, OptionalFactoryForms])
    def test_each_optional_form_holds_none(self, element):
        instance = element(meta=None, items=None, rows=None, payload=None)

        assert instance.meta is None
        assert instance.items is None
        assert instance.rows is None
        assert instance.payload is None

    def test_optional_form_rejects_non_json_content(self):
        with pytest.raises(ValidationError) as exc_info:
            OptionalForms(meta={"placed": datetime.now()})

        assert list(exc_info.value.messages) == ["meta"]


JSON_OBJECT = {
    "none": None,
    "flag": True,
    "count": 3,
    "ratio": 1.5,
    "name": "lamp",
    "tags": ["a", 1, None, [2.5]],
    "nested": {"rows": [{"ok": False}], "empty": {}},
}

JSON_CONTENT = {
    "meta": JSON_OBJECT,
    "items": [None, True, 3, 1.5, "lamp", [1, "a"], JSON_OBJECT],
    "rows": [JSON_OBJECT, {}],
    "payload": [JSON_OBJECT, 1, "a"],
}


@pytest.mark.parametrize("element", ELEMENTS)
class TestJsonContentIsAccepted:
    def test_on_build(self, element):
        instance = element(**JSON_CONTENT)

        for form, value in JSON_CONTENT.items():
            assert getattr(instance, form) == value

    def test_on_assignment(self, element):
        instance = element(**_good())

        for form, value in JSON_CONTENT.items():
            setattr(instance, form, value)
            assert getattr(instance, form) == value

    def test_union_holds_an_object(self, element):
        instance = element(**{**_good(), "payload": JSON_OBJECT})

        assert instance.payload == JSON_OBJECT


class TestSpellings:
    @pytest.mark.parametrize(
        "name",
        [
            "meta",
            "either",
            "reversed_either",
            "typing_dict",
            "typing_optional",
            "typing_union",
        ],
    )
    def test_each_spelling_is_checked(self, name):
        with pytest.raises(ValidationError) as exc_info:
            TypingSpellings(**{name: {"placed": datetime.now()}})

        assert list(exc_info.value.messages) == [name]

    @pytest.mark.parametrize(
        "name, content, path",
        [
            ("typing_list", [datetime(2026, 1, 1)], "[0]"),
            ("typing_rows", [{"placed": datetime(2026, 1, 1)}], "[0].placed"),
        ],
    )
    def test_each_typing_list_spelling_is_checked(self, name, content, path):
        with pytest.raises(ValidationError) as exc_info:
            TypingSpellings(**{name: content})

        assert exc_info.value.messages == {
            name: [f"Value at '{path}' is of type datetime, which is not a JSON type"]
        }

    @pytest.mark.parametrize(
        "name, content, path",
        [
            ("meta", {"placed": datetime(2026, 1, 1)}, "placed"),
            ("typing_dict", {"placed": datetime(2026, 1, 1)}, "placed"),
            ("declared", {"placed": datetime(2026, 1, 1)}, "placed"),
            ("rows", [{"placed": datetime(2026, 1, 1)}], "[0].placed"),
        ],
    )
    def test_each_quoted_spelling_is_checked_on_build(self, name, content, path):
        with pytest.raises(ValidationError) as exc_info:
            QuotedSpellings(**{name: content})

        assert exc_info.value.messages == {
            name: [f"Value at '{path}' is of type datetime, which is not a JSON type"]
        }

    @pytest.mark.parametrize(
        "name, good, bad",
        [
            ("meta", {"ok": 1}, {"placed": datetime(2026, 1, 1)}),
            ("typing_dict", {"ok": 1}, {"placed": datetime(2026, 1, 1)}),
            ("declared", {"ok": 1}, {"placed": datetime(2026, 1, 1)}),
            ("rows", [{"ok": 1}], [{"placed": datetime(2026, 1, 1)}]),
        ],
    )
    def test_each_quoted_spelling_is_checked_on_assignment(self, name, good, bad):
        instance = QuotedSpellings(**{name: good})

        with pytest.raises(ValidationError) as exc_info:
            setattr(instance, name, bad)

        assert list(exc_info.value.messages) == [name]
        assert getattr(instance, name) == good

    def test_deferred_field_declaration_is_checked(self):
        with pytest.raises(ValidationError) as exc_info:
            DeferredItem(meta={"placed": datetime.now()})

        assert exc_info.value.messages == {
            "meta": ["Value at 'placed' is of type datetime, which is not a JSON type"]
        }

    def test_deferred_annotation_is_checked(self):
        with pytest.raises(ValidationError) as exc_info:
            Receipt(meta={"placed": datetime.now()})

        assert exc_info.value.messages == {
            "meta": ["Value at 'placed' is of type datetime, which is not a JSON type"]
        }


def test_a_change_inside_the_stored_value_is_checked():
    instance = FactoryForms(meta={"ok": 1})

    with pytest.raises(ValidationError) as exc:
        instance.meta["at"] = datetime.now()

    assert exc.value.messages == {
        "meta": ["Value at 'at' is of type datetime, which is not a JSON type"]
    }
    assert instance.meta == {"ok": 1}


BAD_CONTENT = {"placed": datetime(2026, 1, 1)}
BAD_MESSAGE = "Value at 'placed' is of type datetime, which is not a JSON type"


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda c: Item(meta=c), id="entity"),
        pytest.param(lambda c: Detail(meta=c), id="value_object"),
        pytest.param(lambda c: Place(meta=c), id="command"),
        pytest.param(lambda c: Placed(meta=c), id="event"),
        pytest.param(lambda c: FindBoards(meta=c), id="query"),
        pytest.param(lambda c: Board(board_id="1", meta=c), id="projection"),
        pytest.param(lambda c: Placing(meta=c), id="process_manager"),
        pytest.param(lambda c: FieldItem(meta=c), id="field_entity"),
        pytest.param(lambda c: FieldDetail(meta=c), id="field_value_object"),
        pytest.param(lambda c: FieldPlace(meta=c), id="field_command"),
        pytest.param(lambda c: FieldPlaced(meta=c), id="field_event"),
        pytest.param(lambda c: FindFieldBoards(meta=c), id="field_query"),
        pytest.param(lambda c: FieldBoard(board_id="1", meta=c), id="field_projection"),
        pytest.param(lambda c: FieldPlacing(meta=c), id="field_process_manager"),
    ],
)
def test_every_element_kind_checks_on_build(build):
    with pytest.raises(ValidationError) as exc_info:
        build(BAD_CONTENT)

    assert exc_info.value.messages == {"meta": [BAD_MESSAGE]}


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: Item(meta={"ok": 1}), id="entity"),
        pytest.param(lambda: Board(board_id="1", meta={"ok": 1}), id="projection"),
        pytest.param(lambda: Placing(meta={"ok": 1}), id="process_manager"),
        pytest.param(lambda: FieldItem(meta={"ok": 1}), id="field_entity"),
        pytest.param(
            lambda: FieldBoard(board_id="1", meta={"ok": 1}), id="field_projection"
        ),
        pytest.param(lambda: FieldPlacing(meta={"ok": 1}), id="field_process_manager"),
    ],
)
def test_every_mutable_element_kind_checks_on_assignment(build):
    instance = build()

    with pytest.raises(ValidationError) as exc_info:
        instance.meta = BAD_CONTENT

    assert exc_info.value.messages == {"meta": [BAD_MESSAGE]}
    assert instance.meta == {"ok": 1}


def _json_checks(cls: type, name: str) -> list[Any]:
    """Return the JSON content checks Pydantic runs on field ``name`` of ``cls``."""
    checks = []
    for item in cls.model_fields[name].metadata:
        func = getattr(item, "func", None)
        if isinstance(func, functools.partial):
            func = func.func
        if func in (_require_json_content, _require_json_content_each):
            checks.append(item)
    return checks


class TestFieldsOutsideTheRule:
    def test_typed_collections_hold_values_json_cannot(self):
        moment = datetime(2026, 1, 1, tzinfo=UTC)

        instance = OtherTypes(prices={"lamp": Decimal("9.99")}, moments=[moment])

        assert instance.prices == {"lamp": Decimal("9.99")}
        assert instance.moments == [moment]

    def test_a_private_name_keeps_its_annotation(self):
        assert OtherTypes.__annotations__["_cache"] == dict[str, Any] | None

    def test_a_private_name_is_not_checked(self):
        # A control: Pydantic never validates a private attribute.
        instance = OtherTypes()
        moment = datetime(2026, 1, 1)

        instance._cache = {"at": moment}

        assert instance._cache == {"at": moment}

    def test_dict_declaration_keeps_one_check(self):
        assert len(_json_checks(DictDeclared, "attributes")) == 1

        with pytest.raises(ValidationError) as exc_info:
            DictDeclared(attributes=BAD_CONTENT)

        assert exc_info.value.messages == {"attributes": [BAD_MESSAGE]}

    @pytest.mark.parametrize("form", list(WRAPS))
    def test_each_form_carries_one_check(self, form):
        for cls in (BareForms, OptionalForms, FactoryForms, OptionalFactoryForms):
            assert len(_json_checks(cls, form)) == 1, cls.__name__

    @pytest.mark.parametrize("form", list(WRAPS))
    def test_a_subclass_keeps_one_check(self, form):
        assert len(_json_checks(ChildForms, form)) == 1

        with pytest.raises(ValidationError) as exc_info:
            ChildForms(**{form: WRAPS[form](datetime(2026, 1, 1))})

        assert list(exc_info.value.messages) == [form]
