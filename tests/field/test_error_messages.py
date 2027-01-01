"""A field's ``error_messages`` text replaces the default message of the check its key names."""

import decimal
from enum import Enum
from typing import Any

import pytest
from pydantic_core import PydanticCustomError, PydanticKnownError

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field
from tests.support.empty_value_texts import VALUE_FIX


def check(value: str) -> None:
    if value == "x":
        raise ValidationError("Unknown code")


def check_with_value_error(value: str) -> None:
    if value == "x":
        raise ValueError("Unknown code")


def check_with_assert(value: str) -> None:
    if value == "x":
        raise AssertionError("Unknown code")


def check_with_custom_error(value: str) -> None:
    if value == "x":
        raise PydanticCustomError("bad_code", "Unknown code")


def check_with_known_error(value: int) -> None:
    if value == 2:
        raise PydanticKnownError("greater_than_equal", {"ge": 3})


class Size(Enum):
    SMALL = "S"
    LARGE = "L"


class Order(Aggregate):
    quantity: int = field(
        default=1,
        min_value=1,
        error_messages={"min_value": "Order at least {min_value}"},
    )
    lines: int = field(default=1, min_value=1)
    sku: str = field(
        default="ABC",
        max_length=5,
        pattern=r"[A-Z]{3}",
        error_messages={"pattern": "Use three capitals"},
    )
    tags: list[str] = field(
        default_factory=list,
        max_length=3,
        error_messages={"max_length": "At most {max_length} tags"},
    )
    count: int = field(default=1, error_messages={"type": "Give a whole number"})
    code: str = field(
        default="ok", validators=[check], error_messages={"type": "Give a code"}
    )


class Limits(Aggregate):
    title: str = field(
        default="title",
        max_length=10,
        min_length=3,
        error_messages={
            "max_length": "Title too long",
            "min_length": "Title too short",
        },
    )
    plain_title: str = field(default="title", max_length=10, min_length=3)
    stock: int = field(
        default=1, max_value=10, error_messages={"max_value": "At most {max_value}"}
    )
    plain_stock: int = field(default=1, max_value=10)
    weight: float = field(
        default=1.0,
        greater_than=0,
        less_than=100,
        error_messages={"greater_than": "Above {greater_than}", "less_than": "Below"},
    )
    plain_weight: float = field(default=1.0, greater_than=0, less_than=100)
    price: decimal.Decimal = field(
        default=decimal.Decimal(1),
        precision=5,
        scale=2,
        min_value=decimal.Decimal("0.5"),
        error_messages={
            "precision": "Too large",
            "scale": "At most {scale} places",
            "min_value": "From {min_value}",
        },
    )
    plain_price: decimal.Decimal = field(
        default=decimal.Decimal(1), precision=5, scale=2
    )
    color: str = field(
        default="red",
        choices=["red", "green"],
        error_messages={"choices": "Pick one of {choices}"},
    )
    plain_color: str = field(default="red", choices=["red", "green"])
    size: Size = field(default=Size.SMALL, error_messages={"type": "Pick a size"})
    braces: str = field(
        default="ab",
        max_length=4,
        error_messages={"max_length": "Use {{braces}} up to {max_length}"},
    )


class Collections(Aggregate):
    labels: set[str] = field(
        default_factory=set,
        max_length=2,
        error_messages={"max_length": "At most {max_length} labels"},
    )
    plain_labels: set[str] = field(default_factory=set, max_length=2)
    attributes: dict[str, int] = field(
        default_factory=lambda: {"a": 1},
        min_length=1,
        error_messages={"min_length": "Give {min_length} attribute"},
    )
    plain_attributes: dict[str, int] = field(default_factory=lambda: {"a": 1})
    scores: list[int] = field(
        default_factory=list, error_messages={"type": "Scores are numbers"}
    )
    plain_scores: list[int] = field(default_factory=list)


class Building(Aggregate):
    name: str = field(error_messages={"required": "Name the building"})
    nickname: str = field(
        default="anon", error_messages={"required": "Give a nickname"}
    )
    plain_nickname: str = field(default="anon")
    slots: list[str] = field(error_messages={"required": "Pick a slot"})
    code: str = field(
        min_length=3,
        error_messages={
            "required": "Give a code",
            "min_length": "At least {min_length}",
        },
    )
    doors: int = field(error_messages={"required": "Every building needs some"})


class Rooms(Aggregate):
    slots: list[str] = field(
        min_length=2,
        error_messages={
            "required": "Pick a slot",
            "min_length": "At least {min_length}",
        },
    )


class Note(Aggregate):
    body: str = field(
        max_length=10,
        sanitize=True,
        error_messages={"max_length": "Keep it to {max_length}"},
    )
    plain_body: str = field(default="x", max_length=10, sanitize=True)


class Payload(Aggregate):
    data: dict[str, Any] = field(
        default_factory=dict, error_messages={"type": "Store JSON"}
    )


class Ledger(Aggregate):
    counts: dict[str, int] = field(
        error_messages={"required": "Give counts", "type": "Counts are numbers"}
    )
    labels: set[str] = field(error_messages={"required": "Give labels"})
    tags: list[str] = field(
        default_factory=list, error_messages={"required": "No empty tag"}
    )
    headers: dict[str, Any] | list[Any] = field(
        error_messages={"type": "Store JSON"}, default_factory=dict
    )
    code: str = field(
        default="ok",
        validators=[check_with_value_error],
        error_messages={"type": "Give a code"},
    )
    asserted_code: str = field(
        default="ok",
        validators=[check_with_assert],
        error_messages={"type": "Give a code"},
    )
    color: str = field(
        default="red",
        choices=["red", "green"],
        error_messages={"choices": "Pick a color", "type": "T", "required": "R"},
    )
    size: Size = field(
        default=Size.SMALL,
        choices=[Size.SMALL],
        error_messages={"choices": "Small only", "type": "Pick a size"},
    )
    summary: str = field(
        default="abcd",
        min_length=3,
        sanitize=True,
        error_messages={"min_length": "At least {min_length}"},
    )
    name: str = field(default="anon", error_messages={"required": "{{name}} needed"})
    count: int = field(default=1, error_messages={"type": "Not a {{number}}"})
    custom_code: str = field(
        default="ok",
        validators=[check_with_custom_error],
        error_messages={"type": "Give a code"},
    )
    known_count: int = field(
        default=5,
        min_value=1,
        validators=[check_with_known_error],
        error_messages={"min_value": "At least {min_value}"},
    )
    payload: dict[str, Any] | list[Any] = field(
        error_messages={"required": "Give a payload"}
    )


class Ranks(Aggregate):
    rank: int = field(
        choices=[1, 2],
        error_messages={"required": "R", "type": "T", "choices": "C"},
    )
    shade: str = field(
        default="a",
        choices=["a", "b"],
        min_length=0,
        error_messages={"choices": "C"},
    )
    tone: str = field(
        default="a",
        choices=["a", "b"],
        min_length=1,
        error_messages={"min_length": "M", "choices": "C"},
    )


LEDGER = {"counts": {"a": 1}, "labels": {"a"}, "payload": {"a": 1}}

ALL = (Order, Limits, Collections, Building, Rooms, Note, Payload, Ledger, Ranks)

BUILDING = {"name": "Tower", "slots": ["a"], "code": "abc", "doors": 1}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in ALL:
        test_domain.register(element)
    test_domain.init(traverse=False)


def messages(element: type, **values: object) -> dict[str, list[str]]:
    with pytest.raises(ValidationError) as exc:
        element(**values)
    return exc.value.messages


class TestArgumentKeys:
    def test_min_value_text_names_the_limit(self):
        assert messages(Order, quantity=0) == {"quantity": ["Order at least 1"]}

    def test_min_value_without_a_text_keeps_the_default(self):
        assert messages(Order, lines=0) == {
            "lines": ["Input should be greater than or equal to 1"]
        }

    def test_pattern_text(self):
        assert messages(Order, sku="abc") == {"sku": ["Use three capitals"]}

    def test_max_length_without_a_text_keeps_the_default_beside_a_pattern_text(self):
        assert messages(Order, sku="ABCDEFG") == {
            "sku": ["String should have at most 5 characters"]
        }

    def test_max_length_on_a_list(self):
        assert messages(Order, tags=["a", "b", "c", "d"]) == {
            "tags": ["At most 3 tags"]
        }

    def test_max_length_and_min_length_on_a_str(self):
        assert messages(Limits, title="a" * 11) == {"title": ["Title too long"]}
        assert messages(Limits, title="ab") == {"title": ["Title too short"]}

    def test_length_checks_without_a_text_keep_the_defaults(self):
        assert messages(Limits, plain_title="a" * 11) == {
            "plain_title": ["String should have at most 10 characters"]
        }
        assert messages(Limits, plain_title="ab") == {
            "plain_title": ["String should have at least 3 characters"]
        }

    def test_max_value(self):
        assert messages(Limits, stock=11) == {"stock": ["At most 10"]}
        assert messages(Limits, plain_stock=11) == {
            "plain_stock": ["Input should be less than or equal to 10"]
        }

    def test_greater_than_and_less_than(self):
        assert messages(Limits, weight=0) == {"weight": ["Above 0"]}
        assert messages(Limits, weight=100) == {"weight": ["Below"]}
        assert messages(Limits, plain_weight=0) == {
            "plain_weight": ["Input should be greater than 0"]
        }
        assert messages(Limits, plain_weight=100) == {
            "plain_weight": ["Input should be less than 100"]
        }

    def test_precision_covers_too_many_digits(self):
        assert messages(Limits, price=decimal.Decimal("1234.5")) == {
            "price": ["Too large"]
        }
        assert messages(Limits, price=decimal.Decimal(123456)) == {
            "price": ["Too large"]
        }

    def test_scale_names_the_declared_value(self):
        assert messages(Limits, price=decimal.Decimal("1.234")) == {
            "price": ["At most 2 places"]
        }

    def test_decimal_limit_formats_as_declared(self):
        assert messages(Limits, price=decimal.Decimal("0.1")) == {"price": ["From 0.5"]}

    def test_decimal_checks_without_a_text_keep_the_defaults(self):
        assert messages(Limits, plain_price=decimal.Decimal("1234.5")) == {
            "plain_price": [
                "Decimal input should have no more than 3 digits before the decimal point"
            ]
        }
        assert messages(Limits, plain_price=decimal.Decimal("1.234")) == {
            "plain_price": ["Decimal input should have no more than 2 decimal places"]
        }

    def test_choices_names_the_declared_list(self):
        assert messages(Limits, color="blue") == {
            "color": ["Pick one of ['red', 'green']"]
        }

    def test_choices_without_a_text_keeps_the_default(self):
        assert messages(Limits, plain_color="blue") == {
            "plain_color": ["Input should be 'red' or 'green'"]
        }

    def test_an_enum_with_no_choices_takes_the_type_text(self):
        assert messages(Limits, size="M") == {"size": ["Pick a size"]}

    def test_double_braces_write_a_literal_brace(self):
        assert messages(Limits, braces="abcde") == {"braces": ["Use {braces} up to 4"]}

    def test_two_failing_fields_each_report_their_own_text(self):
        assert messages(Limits, stock=11, title="ab") == {
            "stock": ["At most 10"],
            "title": ["Title too short"],
        }


class TestCollectionCounts:
    def test_max_length_on_a_set(self):
        assert messages(Collections, labels={"a", "b", "c"}) == {
            "labels": ["At most 2 labels"]
        }
        assert messages(Collections, plain_labels={"a", "b", "c"}) == {
            "plain_labels": [
                "Set should have at most 2 items after validation, not more"
            ]
        }

    def test_min_length_on_a_dict(self):
        assert messages(Collections, attributes={}) == {
            "attributes": ["Give 1 attribute"]
        }
        assert messages(Collections, plain_attributes={"a": "x"}) == {
            "plain_attributes": [
                (
                    "item 'a': Input should be a valid integer, unable to parse "
                    "string as an integer"
                )
            ]
        }

    def test_a_list_item_of_the_wrong_type_takes_the_type_text_with_its_prefix(self):
        assert messages(Collections, scores=[1, "x"]) == {
            "scores": ["item 1: Scores are numbers"]
        }

    def test_a_list_item_without_a_type_text_keeps_the_default(self):
        assert messages(Collections, plain_scores=[1, "x"]) == {
            "plain_scores": [
                "item 1: Input should be a valid integer, unable to parse string as an integer"
            ]
        }


class TestSanitizedLength:
    def test_max_length_text_covers_the_check_after_sanitizing(self):
        value = "a&b&c&d&ef"
        assert len(value) == 10

        assert messages(Note, body=value) == {"body": ["Keep it to 10"]}

    def test_the_check_after_sanitizing_without_a_text_keeps_the_default(self):
        assert messages(Note, body="ok", plain_body="a&b&c&d&ef") == {
            "plain_body": [
                "String has 26 characters after sanitization, exceeding max_length of 10"
            ]
        }


class TestRequired:
    def test_a_missing_value(self):
        values = {k: v for k, v in BUILDING.items() if k != "name"}
        assert messages(Building, **values) == {"name": ["Name the building"]}

    def test_none(self):
        assert messages(Building, **{**BUILDING, "name": None}) == {
            "name": ["Name the building"]
        }

    def test_an_empty_string(self):
        assert messages(Building, **{**BUILDING, "name": ""}) == {
            "name": ["Name the building"]
        }

    def test_an_empty_string_on_a_str_with_a_default(self):
        assert messages(Building, **{**BUILDING, "nickname": ""}) == {
            "nickname": ["Give a nickname"]
        }

    def test_an_empty_string_without_a_text_keeps_the_default(self):
        assert messages(Building, **{**BUILDING, "plain_nickname": ""}) == {
            "plain_nickname": [f"String should have at least 1 character{VALUE_FIX}"]
        }

    def test_an_empty_list(self):
        assert messages(Building, **{**BUILDING, "slots": []}) == {
            "slots": ["Pick a slot"]
        }

    def test_an_empty_list_item(self):
        assert messages(Building, **{**BUILDING, "slots": ["a", ""]}) == {
            "slots": ["item 1: Pick a slot"]
        }

    def test_an_empty_list_item_under_a_declared_count(self):
        assert messages(Rooms, slots=["a", ""]) == {"slots": ["item 1: Pick a slot"]}

    def test_a_short_list_under_a_declared_count_takes_the_min_length_text(self):
        assert messages(Rooms, slots=["a"]) == {"slots": ["At least 2"]}

    def test_a_declared_min_length_takes_an_empty_value(self):
        assert messages(Building, **{**BUILDING, "code": ""}) == {
            "code": ["At least 3"]
        }
        assert messages(Building, **{**BUILDING, "code": "ab"}) == {
            "code": ["At least 3"]
        }

    def test_a_missing_value_under_a_declared_min_length(self):
        values = {k: v for k, v in BUILDING.items() if k != "code"}
        assert messages(Building, **values) == {"code": ["Give a code"]}

    def test_a_field_function_with_required(self):
        values = {k: v for k, v in BUILDING.items() if k != "doors"}
        assert messages(Building, **values) == {"doors": ["Every building needs some"]}


class TestType:
    def test_a_value_that_does_not_parse(self):
        assert messages(Order, count="x") == {"count": ["Give a whole number"]}

    def test_none_on_a_field_with_no_required_check(self):
        assert messages(Order, count=None) == {"count": ["Give a whole number"]}

    def test_a_validators_failure_keeps_its_own_text(self):
        assert messages(Order, code="x") == {"code": ["Unknown code"]}

    def test_a_value_of_the_wrong_type_beside_validators(self):
        assert messages(Order, code=5) == {"code": ["Give a code"]}

    def test_free_form_json_content(self):
        assert messages(Payload, data={"a": {1, 2}}) == {"data": ["Store JSON"]}


def declare(**namespace: object) -> type:
    return type("Declared", (Aggregate,), namespace)


def declare_annotated(annotation: type, declaration: object) -> type:
    return type(
        "Declared",
        (Aggregate,),
        {"__annotations__": {"value": annotation}, "value": declaration},
    )


class TestClassCreation:
    @pytest.mark.parametrize(
        ("annotation", "declaration", "key"),
        [
            (str, field(error_messages={"min_length": "Too short"}), "min_length"),
            (int, field(error_messages={"max_value": "Too many"}), "max_value"),
            (
                str,
                field(validators=[check], error_messages={"validators": "Bad"}),
                "validators",
            ),
            (str, field(sanitize=True, error_messages={"sanitize": "Bad"}), "sanitize"),
            (str, field(error_messages={"description": "Bad"}), "description"),
            (str, field(error_messages={"unique": "Taken"}), "unique"),
            (str, field(error_messages={"frozen": "Fixed"}), "frozen"),
            (str, field(error_messages={"choices": "Pick"}), "choices"),
            (
                str,
                field(default="anon", min_length=3, error_messages={"required": "X"}),
                "required",
            ),
            (int, field(default=1, error_messages={"required": "X"}), "required"),
        ],
    )
    def test_a_key_for_a_check_the_field_does_not_declare_raises(
        self, annotation, declaration, key
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            declare_annotated(annotation, declaration)

        assert "`value`" in str(exc.value)
        assert f"`{key}`" in str(exc.value)

    def test_a_code_key_on_a_field_spec_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            declare(name=FieldSpec(str, error_messages={"invalid": "Bad"}))

        assert "`name`" in str(exc.value)
        assert "`invalid`" in str(exc.value)

    def test_required_on_a_field_spec_that_is_not_required_raises(self):
        with pytest.raises(IncorrectUsageError, match="`required`"):
            declare(name=FieldSpec(str, error_messages={"required": "Bad"}))

    def test_a_placeholder_that_names_another_value_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            declare_annotated(
                str,
                field(max_length=3, error_messages={"max_length": "At most {limit}"}),
            )

        assert "`value`" in str(exc.value)
        assert "`max_length`" in str(exc.value)
        assert "{limit}" in str(exc.value)

    @pytest.mark.parametrize(
        "declaration",
        [
            field(error_messages={"required": "Needs {min_value}"}),
            field(error_messages={"type": "Not a {type}"}),
            field(unique=True, error_messages={"unique": "{unique} taken"}),
            field(max_length=3, error_messages={"max_length": "Up to {}"}),
            field(max_length=3, error_messages={"max_length": "Up to {max_length.x}"}),
        ],
    )
    def test_a_placeholder_a_key_does_not_take_raises(self, declaration):
        with pytest.raises(IncorrectUsageError, match="placeholder"):
            declare_annotated(str, declaration)

    @pytest.mark.parametrize(
        "text", ["At most {", "At most }", "At most {max_length:{width}}"]
    )
    def test_a_text_that_does_not_format_raises(self, text):
        with pytest.raises(IncorrectUsageError, match="does not format"):
            declare_annotated(
                str, field(max_length=3, error_messages={"max_length": text})
            )

    def test_a_value_that_is_not_a_dict_of_texts_raises(self):
        with pytest.raises(IncorrectUsageError, match="dict of texts"):
            declare_annotated(str, field(error_messages={"type": 1}))

    def test_unique_fits_an_identifier(self):
        cls = declare_annotated(
            str,
            field(
                identifier=True,
                max_length=50,
                error_messages={"unique": "Email already taken"},
            ),
        )

        assert cls.__protean_field_meta__["value"].error_messages == {
            "unique": "Email already taken"
        }

    def test_every_argument_key_fits_a_field_that_declares_it(self):
        class Status(Enum):
            NEW = "NEW"
            DONE = "DONE"

        texts = {
            "max_length": "a {max_length}",
            "min_length": "b {min_length}",
            "pattern": "c {pattern}",
            "unique": "d",
            "required": "e",
            "type": "f",
        }
        declare_annotated(
            str,
            field(
                max_length=5,
                min_length=1,
                pattern="[a-z]+",
                unique=True,
                error_messages=texts,
            ),
        )
        declare_annotated(
            decimal.Decimal,
            field(
                precision=4,
                scale=2,
                min_value=0,
                max_value=10,
                error_messages={
                    "precision": "{precision}",
                    "scale": "{scale}",
                    "min_value": "{min_value}",
                    "max_value": "{max_value}",
                },
            ),
        )
        declare_annotated(
            int,
            field(
                greater_than=0,
                less_than=9,
                choices=[1, 2],
                error_messages={
                    "greater_than": "{greater_than}",
                    "less_than": "{less_than}",
                    "choices": "{choices}",
                },
            ),
        )
        cls = declare_annotated(
            Status,
            field(
                default=Status.NEW,
                frozen=True,
                transitions={Status.NEW: [Status.DONE]},
                error_messages={"frozen": "Fixed", "transitions": "{transitions}"},
            ),
        )

        assert set(cls.__protean_field_meta__["value"].error_messages) == {
            "frozen",
            "transitions",
        }

    def test_a_list_field_spec_takes_no_required_text_without_a_floor(self):
        with pytest.raises(IncorrectUsageError, match="`required`"):
            declare(
                tags=FieldSpec(
                    list[str], default=list, error_messages={"required": "X"}
                )
            )


class TestReviewedPaths:
    def test_none_inside_a_dict_takes_the_type_text(self):
        assert messages(Ledger, counts={"a": None}, labels={"a"}, payload={"a": 1}) == {
            "counts": ["item 'a': Counts are numbers"]
        }

    def test_each_failing_dict_value_keeps_its_type_text(self):
        values = {
            "counts": {"a": None, "b": None},
            "labels": {"a"},
            "payload": {"a": 1},
        }
        assert messages(Ledger, **values) == {
            "counts": ["item 'a': Counts are numbers", "item 'b': Counts are numbers"]
        }

    def test_an_empty_dict(self):
        assert messages(Ledger, counts={}, labels={"a"}, payload={"a": 1}) == {
            "counts": ["Give counts"]
        }

    def test_an_empty_set(self):
        assert messages(Ledger, counts={"a": 1}, labels=set(), payload={"a": 1}) == {
            "labels": ["Give labels"]
        }

    def test_an_empty_list_item_on_a_list_with_a_default(self):
        assert messages(Ledger, **LEDGER, tags=["a", ""]) == {
            "tags": ["item 1: No empty tag"]
        }

    def test_an_untyped_dict_reports_its_type_text_once(self):
        assert messages(Ledger, **LEDGER, headers=5) == {"headers": ["Store JSON"]}

    @pytest.mark.parametrize("name", ["code", "asserted_code"])
    def test_a_validators_callable_that_raises_keeps_its_own_text(self, name):
        error = messages(Ledger, **LEDGER, **{name: "x"})[name][0]

        assert error.endswith("Unknown code")
        assert error != "Give a code"

    def test_a_value_of_the_wrong_type_on_a_choices_field(self):
        assert messages(Ledger, **LEDGER, color=5) == {"color": ["T"]}

    def test_an_empty_string_on_a_choices_field(self):
        assert messages(Ledger, **LEDGER, color="") == {"color": ["R"]}

    def test_a_listed_value_on_a_choices_field(self):
        assert messages(Ledger, **LEDGER, color="blue") == {"color": ["Pick a color"]}

    def test_an_enum_member_outside_the_choices(self):
        assert messages(Ledger, **LEDGER, size=Size.LARGE) == {"size": ["Small only"]}

    def test_a_value_that_is_no_enum_member_on_an_enum_with_choices(self):
        assert messages(Ledger, **LEDGER, size="M") == {"size": ["Pick a size"]}

    def test_min_length_text_covers_the_check_after_sanitizing(self):
        assert messages(Ledger, **LEDGER, summary="ab") == {"summary": ["At least 3"]}

    def test_double_braces_under_required(self):
        assert messages(Ledger, **LEDGER, name="") == {"name": ["{name} needed"]}

    def test_double_braces_under_type(self):
        assert messages(Ledger, **LEDGER, count="x") == {"count": ["Not a {number}"]}

    @pytest.mark.parametrize(
        ("name", "value", "text"),
        [
            ("custom_code", "x", "Unknown code"),
            ("known_count", 2, "Input should be greater than or equal to 3"),
        ],
    )
    def test_a_pydantic_error_from_a_validators_callable_keeps_its_own_text(
        self, name, value, text
    ):
        assert messages(Ledger, **LEDGER, **{name: value}) == {name: [text]}

    def test_none_on_a_union_field_takes_the_required_text(self):
        assert messages(Ledger, **{**LEDGER, "payload": None}) == {
            "payload": ["Give a payload"]
        }

    def test_an_empty_string_on_an_int_choices_field_takes_the_type_text(self):
        assert messages(Ranks, rank="") == {"rank": ["T"]}

    def test_an_empty_string_on_a_choices_field_with_no_floor(self):
        assert messages(Ranks, rank=1, shade="") == {"shade": ["C"]}

    def test_an_empty_string_on_a_choices_field_with_a_declared_floor(self):
        assert messages(Ranks, rank=1, tone="") == {"tone": ["M"]}


class TestReviewedClassCreation:
    def test_an_invalid_choice_key_on_a_field_spec_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            declare(
                name=FieldSpec(
                    str, choices=["a"], error_messages={"invalid_choice": "X"}
                )
            )

        assert "`name`" in str(exc.value)
        assert "`invalid_choice`" in str(exc.value)

    def test_a_placeholder_under_frozen_raises(self):
        with pytest.raises(IncorrectUsageError, match="placeholder"):
            declare_annotated(
                str,
                field(default="a", frozen=True, error_messages={"frozen": "{frozen}"}),
            )

    def test_texts_on_a_content_type_raise(self):
        with pytest.raises(IncorrectUsageError) as exc:
            declare(
                tags=FieldSpec(
                    list[str],
                    content_type=FieldSpec(str, error_messages={"max_length": "X"}),
                    default=list,
                )
            )

        assert "`tags`" in str(exc.value)
        assert "`content_type`" in str(exc.value)

    def test_a_change_to_the_dict_after_declaration_is_not_read(self):
        texts = {"max_length": "At most {max_length}"}
        declaration = field(default="a", max_length=3, error_messages=texts)
        texts["max_length"] = "Changed {oops}"

        cls = declare_annotated(str, declaration)

        assert cls.__protean_field_meta__["value"].error_messages == {
            "max_length": "At most {max_length}"
        }
