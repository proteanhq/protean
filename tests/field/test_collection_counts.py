"""``max_length`` and ``min_length`` count the items of a collection field."""

import datetime
import enum
from pathlib import Path
from typing import Any

import pytest
from jsonschema import validate

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.ir.generators.schema import generate_element_schema
from protean.utils import fqn

_REPO = Path(__file__).resolve().parents[2]


class Size(enum.Enum):
    S = "S"
    M = "M"


class Basket(Aggregate):
    tags: list[str] = field(max_length=2, min_length=1)
    codes: set[str] | None = field(max_length=2)
    stock: dict[str, int] | None = field(max_length=1)
    payload: dict[str, Any] | list[Any] | None = field(max_length=1)
    labels: list[str] | None = None
    attributes: dict[str, Any] | list[Any] = field(max_length=1, default_factory=dict)
    names: list[str] = field(max_length=2, default_factory=list)


class Crate(Aggregate):
    codes: set[str] | None = field(min_length=2)
    stock: dict[str, int] | None = field(min_length=2)
    payload: dict[str, Any] | list[Any] | None = field(min_length=2)
    attributes: dict[str, Any] | list[Any] = field(min_length=2, default_factory=dict)
    names: list[str] = field(min_length=2, default_factory=list)


@pytest.fixture
def basket(test_domain):
    test_domain.register(Basket)
    test_domain.init(traverse=False)
    return Basket


def _build(cls, **overrides):
    values = {"tags": ["a"], "codes": None, "stock": None, "payload": None}
    return cls(**{**values, **overrides})


def _schema_of(prop: dict) -> dict:
    """Return the non-null branch of an optional property."""
    if "anyOf" in prop:
        return next(s for s in prop["anyOf"] if s.get("type") != "null")
    return prop


class TestCountsBoundTheValue:
    @pytest.mark.parametrize(
        ("name", "at_limit", "over_limit"),
        [
            ("tags", ["a", "b"], ["a", "b", "c"]),
            ("codes", {"a", "b"}, {"a", "b", "c"}),
            ("stock", {"a": 1}, {"a": 1, "b": 2}),
            ("payload", {"a": 1}, {"a": 1, "b": 2}),
            ("payload", [1], [1, 2]),
            ("attributes", {"a": 1}, {"a": 1, "b": 2}),
            ("attributes", [1], [1, 2]),
            ("names", ["a", "b"], ["a", "b", "c"]),
        ],
    )
    def test_a_value_at_the_limit_builds_and_one_over_fails(
        self, basket, name, at_limit, over_limit
    ):
        assert getattr(_build(basket, **{name: at_limit}), name) == at_limit

        with pytest.raises(ValidationError) as exc:
            _build(basket, **{name: over_limit})

        assert list(exc.value.messages) == [name]

    def test_a_value_under_min_length_fails(self, basket):
        with pytest.raises(ValidationError) as exc:
            _build(basket, tags=[])

        assert list(exc.value.messages) == ["tags"]

    @pytest.mark.parametrize(
        ("name", "at_limit", "under_limit"),
        [
            ("codes", {"a", "b"}, {"a"}),
            ("stock", {"a": 1, "b": 2}, {"a": 1}),
            ("payload", {"a": 1, "b": 2}, {"a": 1}),
            ("payload", [1, 2], [1]),
            ("attributes", {"a": 1, "b": 2}, {"a": 1}),
            ("attributes", [1, 2], [1]),
            ("names", ["a", "b"], ["a"]),
        ],
    )
    def test_a_value_at_min_length_builds_and_one_under_fails(
        self, test_domain, name, at_limit, under_limit
    ):
        test_domain.register(Crate)
        test_domain.init(traverse=False)

        values = {
            "codes": {"a", "b"},
            "stock": {"a": 1, "b": 2},
            "payload": None,
            "attributes": {"a": 1, "b": 2},
            "names": ["a", "b"],
        }
        assert getattr(Crate(**{**values, name: at_limit}), name) == at_limit

        with pytest.raises(ValidationError) as exc:
            Crate(**{**values, name: under_limit})

        assert list(exc.value.messages) == [name]

    def test_a_required_list_without_min_length_refuses_an_empty_list(
        self, test_domain
    ):
        class Shelf(Aggregate):
            items: list[str]

        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shelf(items=[])

        assert list(exc.value.messages) == ["items"]

    def test_a_default_factory_over_the_count_fails_on_the_instance(self, test_domain):
        class Shelf(Aggregate):
            items: list[str] = field(
                default_factory=lambda: ["a", "b", "c"], max_length=2
            )

        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Shelf()

        assert list(exc.value.messages) == ["items"]


class TestCountsInTheIR:
    @pytest.fixture
    def element(self, basket, test_domain):
        ir = IRBuilder(test_domain).build()
        return ir["clusters"][fqn(Basket)]["aggregate"]

    def test_the_ir_entry_holds_the_counts(self, element):
        fields = element["fields"]
        assert fields["tags"]["max_length"] == 2
        assert fields["tags"]["min_length"] == 1
        assert fields["stock"]["max_length"] == 1
        assert fields["payload"]["max_length"] == 1
        assert fields["attributes"]["max_length"] == 1
        assert fields["names"]["max_length"] == 2

    def test_a_set_holds_its_counts(self, test_domain):
        class Bin(Aggregate):
            codes: set[str] = field(max_length=2, min_length=1)

        test_domain.register(Bin)
        test_domain.init(traverse=False)
        element = IRBuilder(test_domain).build()["clusters"][fqn(Bin)]["aggregate"]

        entry = element["fields"]["codes"]
        assert entry["type"] == "Set"
        assert entry["max_length"] == 2
        assert entry["min_length"] == 1
        schema = generate_element_schema(element)["properties"]["codes"]
        assert schema["maxItems"] == 2
        assert schema["minItems"] == 1

    def test_a_list_without_counts_has_no_count_keys(self, element):
        assert "max_length" not in element["fields"]["labels"]
        assert "min_length" not in element["fields"]["labels"]

    def test_the_ir_validates_against_the_schema(self, basket, test_domain):
        validate(IRBuilder(test_domain).build(), load_schema())

    @pytest.mark.parametrize(
        "definition",
        [
            "field_standard",
            "field_value_object_list",
            "field_value_object_set",
            "field_value_object_dict",
        ],
    )
    def test_the_schema_lists_the_count_keys(self, definition):
        properties = load_schema()["$defs"][definition]["properties"]
        assert properties["max_length"]["type"] == "integer"
        assert properties["min_length"]["type"] == "integer"

    def test_the_two_schema_copies_are_identical(self):
        packaged = _REPO / "src/protean/ir/schema/v0.5.0/schema.json"
        published = _REPO / "docs/assets/ir/v0.5.0/schema.json"
        assert packaged.read_bytes() == published.read_bytes()


class TestCountsInTheJsonSchema:
    @pytest.fixture
    def properties(self, basket, test_domain):
        ir = IRBuilder(test_domain).build()
        element = ir["clusters"][fqn(Basket)]["aggregate"]
        return generate_element_schema(element)["properties"]

    def test_a_list_writes_max_and_min_items(self, properties):
        assert properties["tags"]["maxItems"] == 2
        assert properties["tags"]["minItems"] == 1

    def test_a_dict_with_no_default_writes_max_properties_and_a_floor_of_one(
        self, properties
    ):
        stock = _schema_of(properties["stock"])
        assert stock["maxProperties"] == 1
        assert stock["minProperties"] == 1

    def test_a_dict_writes_min_properties(self, test_domain):
        test_domain.register(Crate)
        test_domain.init(traverse=False)
        element = IRBuilder(test_domain).build()["clusters"][fqn(Crate)]["aggregate"]

        stock = _schema_of(generate_element_schema(element)["properties"]["stock"])

        assert stock["minProperties"] == 2
        assert "minItems" not in stock

    def test_a_list_without_counts_writes_no_item_keys(self, properties):
        labels = _schema_of(properties["labels"])
        assert labels["type"] == "array"
        assert "maxItems" not in labels
        assert "minItems" not in labels


class TestCountsFitCheck:
    @pytest.mark.parametrize(
        "annotation",
        [int, bool, Size, datetime.date],
        ids=["int", "bool", "enum", "date"],
    )
    @pytest.mark.parametrize("keyword", ["max_length", "min_length"])
    def test_a_count_on_a_scalar_type_raises(self, annotation, keyword):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Widget",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"amount": annotation},
                    "amount": field(**{keyword: 1}),
                },
            )

        message = str(exc.value)
        assert "`amount`" in message
        assert f"`{keyword}`" in message

    def test_a_count_fits_an_optional_list_and_the_free_form_union(self):
        class Holder(Aggregate):
            tags: list[str] | None = field(max_length=3)
            blob: dict[str, Any] | list[Any] | None = field(min_length=1)

        meta = Holder.__protean_field_meta__
        assert meta["tags"].max_length == 3
        assert meta["blob"].min_length == 1

    @pytest.mark.parametrize(
        "annotation",
        [list[str] | int, list[str] | set[str]],
        ids=["list-or-int", "list-or-set"],
    )
    def test_a_count_on_a_union_with_another_arm_raises_the_union_refusal(
        self, annotation
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Widget",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"tags": annotation},
                    "tags": field(max_length=1),
                },
            )

        message = str(exc.value)
        assert "`tags`" in message
        assert "A field holds one type" in message

    @pytest.mark.parametrize(
        ("annotation", "count", "shown"),
        [
            (list[str], -1, "`-1`"),
            (list[str], True, "`True`"),
            (list[str], 1.5, "`1.5`"),
            (dict[str, Any] | list[Any], -1, "`-1`"),
            (str, -1, "`-1`"),
        ],
        ids=["negative", "bool", "float", "dict-or-list", "str"],
    )
    @pytest.mark.parametrize("keyword", ["max_length", "min_length"])
    def test_a_count_that_is_not_a_whole_number_raises(
        self, annotation, count, shown, keyword
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Widget",
                (Aggregate,),
                {
                    "__module__": __name__,
                    "__annotations__": {"tags": annotation},
                    "tags": field(**{keyword: count}),
                },
            )

        assert (
            f"`tags` of `Widget` declares `{keyword}` as {shown}. `{keyword}` "
            f"takes a whole number of zero or more." in str(exc.value)
        )

    @pytest.mark.parametrize(
        "declaration",
        [
            FieldSpec(dict | list, max_length=-1, default=dict),
            FieldSpec(str, max_length=-1),
        ],
        ids=["dict", "string"],
    )
    def test_a_negative_count_on_a_field_spec_raises(self, declaration):
        with pytest.raises(IncorrectUsageError, match="`max_length` as `-1`"):
            type("Widget", (Aggregate,), {"__module__": __name__, "tags": declaration})

    def test_min_length_above_max_length_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Widget(Aggregate):
                tags: list[str] = field(max_length=1, min_length=3)

        assert "`min_length` as 3, above its `max_length` of 1" in str(exc.value)

    def test_equal_counts_build(self):
        class Widget(Aggregate):
            tags: list[str] = field(max_length=2, min_length=2)

        assert Widget.__protean_field_meta__["tags"].min_length == 2

    def test_pattern_still_refuses_a_list(self):
        with pytest.raises(IncorrectUsageError, match="`tags`"):

            class Holder(Aggregate):
                tags: list[str] = field(pattern=r"\w+")
