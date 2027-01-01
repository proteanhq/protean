"""An untyped dict field accepts only JSON content.

A value the field cannot store as JSON (a ``datetime``, a ``Decimal``, a set,
a tuple, an enum member, a float that is not finite, an int too long for
``json.dumps``, any other object, or a non-``str`` key) raises
``ValidationError`` keyed on the field name, on construction and on assignment.
"""

import sys
from datetime import datetime
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Any

import pytest
from pydantic_core import PydanticCustomError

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
from protean.fields import FieldSpec, auto, field
from protean.fields.spec import _require_json_content
from protean.utils.mixins import handle


class Thing:
    pass


class Size(IntEnum):
    SMALL = 1


class Colour(StrEnum):
    RED = "red"


class BadRepr:
    def __repr__(self):
        raise RuntimeError("no repr")

    def __hash__(self):
        return 1


class Product(Aggregate):
    name: str | None = None
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class Dimension(ValueObject):
    unit: str | None = None


class Shelf(Aggregate):
    dimensions: dict[str, Dimension] = field(default_factory=dict)
    readings = FieldSpec(list[Any], default=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    grids = FieldSpec(
        list[list[dict | list]],
        content_type=FieldSpec(list[dict | list], content_type=FieldSpec(dict | list)),
        default=list,
    )


class Variant(Entity, part_of=Product):
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class Spec(ValueObject):
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class TagProduct(Command, part_of=Product):
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class ProductTagged(Event, part_of=Product):
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class ProductView(Projection):
    view_id: str = auto(identifier=True)
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class FindProducts(Query, part_of=ProductView):
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)


class Tagging(ProcessManager, stream_categories=["test::product"]):
    product_id: str | None = None
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)

    @handle(ProductTagged, start=True, correlate="product_id")
    def on_tagged(self, event):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Product)
    test_domain.register(Dimension)
    test_domain.register(Shelf)
    test_domain.register(Variant)
    test_domain.register(Spec)
    test_domain.register(TagProduct)
    test_domain.register(ProductTagged)
    test_domain.register(ProductView)
    test_domain.register(FindProducts)
    test_domain.register(Tagging)
    test_domain.init(traverse=False)


NON_JSON_VALUES = [
    pytest.param(datetime(2026, 1, 1), "datetime", id="datetime"),
    pytest.param(Decimal("9.99"), "Decimal", id="decimal"),
    pytest.param({"red", "blue"}, "set", id="set"),
    pytest.param(("red", "blue"), "tuple", id="tuple"),
    pytest.param(Thing(), "Thing", id="object"),
    pytest.param(Size.SMALL, "Size", id="int_enum"),
    pytest.param(Colour.RED, "Colour", id="str_enum"),
]


# Each wrapping puts valid items before and after the bad value, so a walk that
# checks only the first or the last item fails the test.
WRAPPINGS = {
    "in_dict": ({"ok": 1, "listed_at": None, "after": 2}, "'listed_at'"),
    "in_list": ({"history": ["ok", None, "after"]}, "'history[1]'"),
    "in_list_in_dict": (
        {"items": [{"ok": 1}, {"meta": {"ok": 1, "at": None}}]},
        "'items[1].meta.at'",
    ),
    "in_top_level_list": ([{"at": 1}, {"at": None}, {"at": 2}], "'[1].at'"),
}


def _wrap(wrapping, value):
    """Return the wrapping's content with ``value`` in place of its ``None``."""
    content, location = WRAPPINGS[wrapping]

    def replace(node):
        if node is None:
            return value
        if isinstance(node, dict):
            return {k: replace(v) for k, v in node.items()}
        if isinstance(node, list):
            return [replace(v) for v in node]
        return node

    return replace(content), location


def _error_messages(exc_info):
    messages = exc_info.value.messages
    assert list(messages) == ["attributes"]
    return messages["attributes"]


@pytest.mark.parametrize("value, type_name", NON_JSON_VALUES)
@pytest.mark.parametrize("wrapping", list(WRAPPINGS))
class TestNonJsonValueIsRejected:
    def test_on_construction(self, value, type_name, wrapping):
        content, location = _wrap(wrapping, value)

        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes=content)

        assert _error_messages(exc_info) == [
            f"Value at {location} is of type {type_name}, which is not a JSON type"
        ]

    def test_on_assignment(self, value, type_name, wrapping):
        content, location = _wrap(wrapping, value)
        product = Product(name="Lamp")

        with pytest.raises(ValidationError) as exc_info:
            product.attributes = content

        assert _error_messages(exc_info) == [
            f"Value at {location} is of type {type_name}, which is not a JSON type"
        ]
        assert product.attributes == {}


@pytest.mark.parametrize(
    "value, type_name",
    [
        pytest.param({"red", "blue"}, "set", id="set"),
        pytest.param(frozenset({"red"}), "frozenset", id="frozenset"),
        pytest.param(("red", "blue"), "tuple", id="tuple"),
        pytest.param((c for c in "ab"), "generator", id="generator"),
    ],
)
def test_a_whole_value_that_is_not_a_dict_or_list_is_rejected(value, type_name):
    with pytest.raises(ValidationError) as exc_info:
        Product(name="Lamp", attributes=value)

    assert _error_messages(exc_info) == [
        f"Value at the top level is of type {type_name}, which is not a JSON type"
    ]


@pytest.mark.parametrize("number", [float("nan"), float("inf"), float("-inf")])
class TestNonFiniteFloatIsRejected:
    def test_on_construction(self, number):
        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes={"ok": 1.5, "weight": number})

        assert _error_messages(exc_info) == [
            f"Value at 'weight' is {number!r}, which is not a JSON number"
        ]

    def test_on_assignment(self, number):
        product = Product(name="Lamp")

        with pytest.raises(ValidationError):
            product.attributes = [1.5, number]

        assert product.attributes == {}


class TestIntTooLongForJsonIsRejected:
    def test_on_construction(self):
        limit = sys.get_int_max_str_digits()

        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes={"ok": 1, "serial": [10**limit]})

        assert _error_messages(exc_info) == [
            (
                f"Value at 'serial[0]' is an int with more than {limit} digits, "
                "which json.dumps cannot write"
            )
        ]

    def test_on_assignment(self):
        product = Product(name="Lamp")

        with pytest.raises(ValidationError):
            product.attributes = {"serial": -(10 ** sys.get_int_max_str_digits())}

        assert product.attributes == {}

    def test_an_int_at_the_limit_is_accepted(self):
        largest = 10 ** sys.get_int_max_str_digits() - 1

        product = Product(name="Lamp", attributes={"serial": largest})

        assert product.attributes == {"serial": largest}


NON_STR_KEYS = [
    pytest.param({1: "first"}, "Key 1 at the top level is of type int", id="top_level"),
    pytest.param(
        {"ok": 1, "nested": {"ok": 1, 1: "first"}},
        "Key 1 at 'nested' is of type int",
        id="nested",
    ),
    pytest.param(
        {"rows": [{"ok": 1}, {(1, 2): "x"}]},
        "Key (1, 2) at 'rows[1]' is of type tuple",
        id="in_list",
    ),
    pytest.param(
        {Colour.RED: "x"},
        "Key <Colour.RED: 'red'> at the top level is of type Colour",
        id="str_enum",
    ),
]


@pytest.mark.parametrize("value, prefix", NON_STR_KEYS)
class TestNonStrKeyIsRejected:
    def test_on_construction(self, value, prefix):
        with pytest.raises(ValidationError) as exc_info:
            Product(name="Lamp", attributes=value)

        assert _error_messages(exc_info) == [f"{prefix}, but a JSON key must be a str"]

    def test_on_assignment(self, value, prefix):
        product = Product(name="Lamp")

        with pytest.raises(ValidationError) as exc_info:
            product.attributes = value

        assert _error_messages(exc_info) == [f"{prefix}, but a JSON key must be a str"]
        assert product.attributes == {}


def test_a_key_whose_repr_raises_is_rejected_with_the_validation_error():
    with pytest.raises(ValidationError) as exc_info:
        Product(name="Lamp", attributes={BadRepr(): "x"})

    [message] = _error_messages(exc_info)
    assert message.startswith("Key <BadRepr instance at ")
    assert message.endswith(
        "at the top level is of type BadRepr, but a JSON key must be a str"
    )


BAD_CONTENT = {"listed_at": datetime(2026, 1, 1)}
BAD_MESSAGE = "Value at 'listed_at' is of type datetime, which is not a JSON type"


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda c: Product(attributes=c), id="aggregate"),
        pytest.param(lambda c: Variant(attributes=c), id="entity"),
        pytest.param(lambda c: Spec(attributes=c), id="value_object"),
        pytest.param(lambda c: TagProduct(attributes=c), id="command"),
        pytest.param(lambda c: ProductTagged(attributes=c), id="event"),
        pytest.param(lambda c: ProductView(view_id="1", attributes=c), id="projection"),
        pytest.param(lambda c: FindProducts(attributes=c), id="query"),
        pytest.param(lambda c: Tagging(attributes=c), id="process_manager"),
    ],
)
def test_every_element_kind_checks_on_construction(build):
    with pytest.raises(ValidationError) as exc_info:
        build(BAD_CONTENT)

    assert exc_info.value.messages == {"attributes": [BAD_MESSAGE]}


@pytest.mark.parametrize(
    "element",
    [
        pytest.param(lambda: Product(), id="aggregate"),
        pytest.param(lambda: Variant(), id="entity"),
        pytest.param(lambda: ProductView(view_id="1"), id="projection"),
    ],
)
def test_every_mutable_element_kind_checks_on_assignment(element):
    instance = element()

    with pytest.raises(ValidationError) as exc_info:
        instance.attributes = BAD_CONTENT

    assert exc_info.value.messages == {"attributes": [BAD_MESSAGE]}
    assert instance.attributes == {}


class TestErrorMessage:
    def test_names_the_type_and_the_path(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({"items": [{"listed_at": datetime(2026, 1, 1)}]})

        assert str(exc_info.value) == (
            "Value at 'items[0].listed_at' is of type datetime, which is not a JSON type"
        )

    def test_names_a_bad_key_and_its_path(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({"meta": {1: "first"}})

        assert str(exc_info.value) == (
            "Key 1 at 'meta' is of type int, but a JSON key must be a str"
        )

    def test_names_a_list_index(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content([Decimal(1)])

        assert str(exc_info.value) == (
            "Value at '[0]' is of type Decimal, which is not a JSON type"
        )

    def test_names_the_top_level(self):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({"red"})

        assert str(exc_info.value) == (
            "Value at the top level is of type set, which is not a JSON type"
        )

    @pytest.mark.parametrize(
        "key, location",
        [("a.b", "'[\"a.b\"]'"), ("", "'[\"\"]'"), ("x[0]", "'[\"x[0]\"]'")],
    )
    def test_quotes_a_key_that_is_not_a_plain_name(self, key, location):
        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content({key: {1}})

        assert str(exc_info.value) == (
            f"Value at {location} is of type set, which is not a JSON type"
        )

    def test_names_content_that_contains_itself(self):
        content = {"ok": 1}
        content["me"] = content

        with pytest.raises(PydanticCustomError) as exc_info:
            _require_json_content(content)

        assert str(exc_info.value) == (
            "Value at 'me' contains itself, which JSON cannot store"
        )


JSON_CONTENT = {
    "name": "Lamp",
    "price": 9.5,
    "stock": 3,
    "active": True,
    "discontinued": False,
    "note": None,
    "tags": ["red", "blue"],
    "sizes": [{"label": "S", "widths": [1, 2.5]}, {"label": "M", "widths": []}],
    "nested": {"deeper": {"deepest": [None, True, 0, ""]}},
    "empty": {},
}


class TestJsonContentIsAccepted:
    def test_nested_json_content_persists_and_loads_back_equal(self, test_domain):
        product = Product(name="Lamp", attributes=JSON_CONTENT)
        test_domain.repository_for(Product).add(product)

        loaded = test_domain.repository_for(Product).get(product.id)

        assert loaded.attributes == JSON_CONTENT

    def test_top_level_list(self):
        product = Product(name="Lamp", attributes=[1, "two", {"three": [3.0]}])

        assert product.attributes == [1, "two", {"three": [3.0]}]

    def test_deeply_nested_content(self):
        content = innermost = {}
        for _ in range(5000):
            innermost["child"] = {}
            innermost = innermost["child"]

        product = Product(name="Lamp", attributes=content)

        assert product.attributes is not None

    def test_the_same_dict_twice(self):
        shared = {"label": "S"}

        product = Product(name="Lamp", attributes={"a": shared, "b": [shared]})

        assert product.attributes == {"a": shared, "b": [shared]}

    def test_empty_dict_and_default(self):
        assert Product(name="Lamp", attributes={}).attributes == {}
        assert Product(name="Lamp").attributes == {}

    def test_assignment(self):
        product = Product(name="Lamp")

        product.attributes = JSON_CONTENT

        assert product.attributes == JSON_CONTENT


class TestFieldsOutsideTheRule:
    def test_from_dict_builds_each_value_object_of_a_typed_dict(self):
        shelf = Shelf.from_dict(
            {"dimensions": {"width": Dimension(unit="cm"), "height": {"unit": "mm"}}}
        )

        assert shelf.dimensions == {
            "width": Dimension(unit="cm"),
            "height": Dimension(unit="mm"),
        }

    def test_list_of_dicts_accepts_json_content(self):
        shelf = Shelf(rows=[{"at": "2026-01-01"}, {"tags": ["a"]}])

        assert shelf.rows == [{"at": "2026-01-01"}, {"tags": ["a"]}]

    def test_list_of_dicts_rejects_other_content(self):
        with pytest.raises(ValidationError) as exc_info:
            Shelf(rows=[{"ok": 1}, {"at": datetime(2026, 1, 1)}])

        assert exc_info.value.messages == {
            "rows": ["Value at '[1].at' is of type datetime, which is not a JSON type"]
        }

    def test_list_of_dicts_accepts_a_tuple_or_generator(self):
        from_tuple = Shelf(rows=({"ok": 1},))
        from_generator = Shelf(rows=({"ok": n} for n in range(2)))

        assert from_tuple.rows == [{"ok": 1}]
        assert from_generator.rows == [{"ok": 0}, {"ok": 1}]

    def test_list_of_dicts_rejects_a_tuple_inside_a_dict(self):
        with pytest.raises(ValidationError) as exc_info:
            Shelf(rows=({"ok": (1, 2)},))

        assert exc_info.value.messages == {
            "rows": ["Value at '[0].ok' is of type tuple, which is not a JSON type"]
        }

    def test_nested_list_of_dicts_accepts_json_content(self):
        shelf = Shelf(grids=(({"at": "2026-01-01"},), [{"tags": ["a"]}]))

        assert shelf.grids == [[{"at": "2026-01-01"}], [{"tags": ["a"]}]]

    def test_nested_list_of_dicts_rejects_other_content(self):
        with pytest.raises(ValidationError) as exc_info:
            Shelf(grids=[[{"ok": 1}], [{"at": datetime(2026, 1, 1)}]])

        assert exc_info.value.messages == {
            "grids": [
                "Value at '[1][0].at' is of type datetime, which is not a JSON type"
            ]
        }

    def test_nested_list_of_dicts_rejects_other_content_on_assignment(self):
        shelf = Shelf(grids=[[{"ok": 1}]])

        with pytest.raises(ValidationError) as exc_info:
            shelf.grids = [[{"at": datetime(2026, 1, 1)}]]

        assert exc_info.value.messages == {
            "grids": [
                "Value at '[0][0].at' is of type datetime, which is not a JSON type"
            ]
        }
        assert shelf.grids == [[{"ok": 1}]]

    def test_untyped_list_still_accepts_a_datetime(self):
        moment = datetime(2026, 1, 1)

        shelf = Shelf(readings=[moment])

        assert shelf.readings == [moment]


def test_a_process_manager_checks_on_assignment():
    manager = Tagging()

    with pytest.raises(ValidationError) as exc_info:
        manager.attributes = BAD_CONTENT

    assert exc_info.value.messages == {"attributes": [BAD_MESSAGE]}
    assert manager.attributes == {}
