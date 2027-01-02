"""A field of a plain class, declared with ``field(converter=..., serializer=...)``."""

import datetime
import functools
import inspect
import typing
from collections.abc import Iterator
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Protocol, TypedDict

import pytest
from pydantic import HttpUrl

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    F,
    Index,
    ProcessManager,
    Projection,
    Q,
    Query,
    ValueObject,
    handle,
)
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.fields.resolved import serialize_custom_value
from protean.utils.reflection import fields
from tests.field.coupons import (
    CouponCode,
    CouponDumper,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
    make_coupon_from_number,
)


class Order(Aggregate):
    number: str = field(max_length=20)
    coupon: CouponCode | None = field(
        default=None, converter=make_coupon, serializer=dump_coupon
    )


class Voucher(Aggregate):
    coupon: CouponCode = field(converter=make_coupon, serializer=dump_coupon)


type Coupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon)
]
type ParsedCoupon = Annotated[
    CouponCode, field(converter=CouponCode, serializer=dump_coupon)
]
type DescribedCoupon = Annotated[Coupon, field(description="A discount code")]
type CouponWithoutSerializer = Annotated[CouponCode, field(converter=make_coupon)]
type LayeredCoupon = Annotated[
    CouponWithoutSerializer, field(serializer=dump_coupon_number)
]


def declare(
    annotation: Any, value: Any = None, base: type = Aggregate, **keywords: Any
) -> type:
    """Return an element class ``Basket`` with one field ``coupon``."""
    namespace: dict[str, Any] = {
        "__annotations__": {"coupon": annotation},
        "__module__": __name__,
    }
    if value is not None:
        namespace["coupon"] = value
    return type("Basket", (base,), namespace, **keywords)


@pytest.fixture
def held(test_domain):
    """Return a function that registers a class in the domain and returns it."""

    def hold(cls: type) -> type:
        test_domain.register(cls)
        test_domain.init(traverse=False)
        return cls

    return hold


def refusal(annotation: Any, value: Any = None) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        declare(annotation, value)
    message = str(exc.value)
    assert "Basket" in message
    assert "coupon" in message
    return message


class Rate(Enum):
    LOW = 0.5


def without_return(coupon: CouponCode):
    return coupon.code


def returning_unknown(coupon: CouponCode) -> "NoSuchType":  # noqa: F821
    return coupon.code


def returning_none(coupon: CouponCode) -> None:
    return None


def returning_coupon(coupon: CouponCode) -> CouponCode:
    return coupon


def returning_optional(coupon: CouponCode) -> str | None:
    return coupon.code


def returning_typed_list(coupon: CouponCode) -> list[str]:
    return [coupon.code]


def returning_optional_json(
    coupon: CouponCode,
) -> dict[str, Any] | list[Any] | None:
    return None


def returning_union(coupon: CouponCode) -> int | str:
    return coupon.code


async def awaited(value: Any) -> str:
    return "SAVE10"


def yielding(value: Any) -> Iterator[str]:
    yield "SAVE10"


class AwaitedDumper:
    async def __call__(self, value: Any) -> str:
        return "SAVE10"


class YieldingDumper:
    def __call__(self, value: Any) -> Iterator[str]:
        yield "SAVE10"


# Each function by its test id, with the name its message shows.
DEFERRED = {
    "awaited": (awaited, "awaited"),
    "yielding": (yielding, "yielding"),
    "AwaitedDumper()": (AwaitedDumper(), "AwaitedDumper"),
    "YieldingDumper()": (YieldingDumper(), "YieldingDumper"),
    "partial": (functools.partial(awaited), "awaited"),
    "partial(AwaitedDumper())": (functools.partial(AwaitedDumper()), "AwaitedDumper"),
    "partial(YieldingDumper())": (
        functools.partial(YieldingDumper()),
        "YieldingDumper",
    ),
}


class CouponDict(TypedDict):
    code: str


class CouponLike(Protocol):
    code: str


class TestSignature:
    @pytest.mark.parametrize("option", ["converter", "serializer"])
    def test_field_and_each_overload_take_the_option(self, option):
        overloads = typing.get_overloads(field)
        assert len(overloads) > 0
        for signature in [field, *overloads]:
            assert inspect.signature(signature).parameters[option].default is None

    def test_repr_names_both_functions(self):
        text = repr(field(converter=make_coupon, serializer=dump_coupon))
        assert "converter=make_coupon" in text
        assert "serializer=dump_coupon" in text


class TestRefusals:
    def test_missing_serializer_is_named(self):
        message = refusal(CouponCode, field(converter=make_coupon))
        assert "sets `converter` and no `serializer`. Set `serializer` too." in message

    def test_missing_converter_is_named(self):
        message = refusal(CouponCode, field(serializer=dump_coupon))
        assert "sets `serializer` and no `converter`. Set `converter` too." in message

    @pytest.mark.parametrize(
        ("options", "missing"),
        [
            ({"converter": make_coupon}, "serializer"),
            ({"serializer": dump_coupon}, "converter"),
        ],
    )
    def test_an_annotation_that_resolves_later_is_checked_at_init(
        self, test_domain, monkeypatch, options, missing
    ):
        cls = declare("NamedLater | None", field(default=None, **options))
        test_domain.register(cls)
        monkeypatch.setitem(globals(), "NamedLater", LateCode)
        with pytest.raises(IncorrectUsageError, match=f"Set `{missing}` too"):
            test_domain.init(traverse=False)

    def test_both_options_over_a_legal_type_that_resolves_later_are_refused(
        self, test_domain, monkeypatch
    ):
        test_domain.register(
            declare("NamedLater", field(converter=make_late, serializer=dump_late))
        )
        monkeypatch.setitem(globals(), "NamedLater", str)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "`coupon` of `Basket` declares `converter`" in str(exc.value)

    @pytest.mark.parametrize("option", ["converter", "serializer"])
    @pytest.mark.parametrize("value", ["text", 5])
    def test_an_option_that_is_not_callable_is_refused(self, option, value):
        options = {"converter": make_coupon, "serializer": dump_coupon, option: value}
        message = refusal(CouponCode, field(**options))
        assert f"declares `{option}` as {value!r}, which is not callable" in message

    @pytest.mark.parametrize("option", ["converter", "serializer"])
    @pytest.mark.parametrize("function", DEFERRED)
    def test_a_function_that_returns_no_value_is_refused(self, option, function):
        value, name = DEFERRED[function]
        options = {"converter": make_coupon, "serializer": dump_coupon, option: value}
        message = refusal(CouponCode, field(**options))
        assert f"declares `{option}` as `{name}`, which is an `async def`" in message

    @pytest.mark.parametrize("annotation", [CouponDict, CouponLike])
    def test_a_class_isinstance_cannot_test_is_refused(self, annotation):
        message = refusal(
            annotation, field(converter=make_coupon, serializer=dump_coupon)
        )
        assert "value object" in message

    @pytest.mark.parametrize(
        "bound", ["min_value", "max_value", "greater_than", "less_than"]
    )
    def test_a_bound_on_a_text_serializer_is_refused(self, bound):
        message = refusal(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, **{bound: 1}),
        )
        assert f"declares `{bound}`, and its serializer `dump_coupon`" in message
        assert "fits only `int`, `float`, `Decimal`" in message

    @pytest.mark.parametrize("annotation", [CouponCode, CouponCode | None])
    def test_neither_option_names_both_forms(self, annotation):
        message = refusal(annotation)
        assert "value object" in message
        assert "field(converter=..., serializer=...)" in message

    def test_neither_option_on_a_field_call_names_both_forms(self):
        message = refusal(CouponCode, field(description="A code"))
        assert "field(converter=..., serializer=...)" in message

    @pytest.mark.parametrize(
        "options", [{}, {"converter": make_coupon, "serializer": dump_coupon}]
    )
    def test_a_list_of_the_class_names_a_value_object_only(self, options):
        message = refusal(list[CouponCode], field(**options))
        assert "value object" in message
        assert "converter" not in message

    @pytest.mark.parametrize("options", [{"converter": str.lower}, {"serializer": str}])
    def test_either_option_on_a_legal_type_names_validators(self, options):
        message = refusal(str, field(**options))
        assert "validators=[...]" in message
        assert next(iter(options)) in message

    def test_choices_with_converter_names_both(self):
        message = refusal(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, choices=["SAVE10"]),
        )
        assert "choices" in message
        assert "converter" in message

    @pytest.mark.parametrize("serializer", [lambda c: c.code, str, without_return])
    def test_a_missing_return_annotation_is_named(self, serializer):
        message = refusal(
            CouponCode, field(converter=make_coupon, serializer=serializer)
        )
        assert "no return annotation" in message

    @pytest.mark.parametrize(
        ("serializer", "shown"),
        [
            (returning_coupon, "CouponCode"),
            (returning_none, "None"),
            (returning_optional, "str | None"),
            (returning_typed_list, "list[str]"),
            (returning_optional_json, "dict[str, Any] | list[Any] | None"),
            (returning_union, "int | str"),
        ],
    )
    def test_a_return_annotation_no_store_holds_is_named(self, serializer, shown):
        message = refusal(
            CouponCode, field(converter=make_coupon, serializer=serializer)
        )
        assert shown in message
        assert serializer.__name__ in message
        assert "`list[dict[str, Any]]`" in message

    def test_an_annotation_that_does_not_evaluate_names_the_serializer(self):
        message = refusal(
            CouponCode, field(converter=make_coupon, serializer=returning_unknown)
        )
        assert "returning_unknown" in message
        assert "NoSuchType" in message

    def test_a_shared_type_with_one_option_names_the_missing_one(self):
        assert "serializer" in refusal(CouponWithoutSerializer)

    @pytest.mark.parametrize(
        ("annotation", "advice"),
        [(HttpUrl, "Write `str`"), (Rate, "Write an Enum whose values are all")],
    )
    def test_both_options_do_not_make_a_pydantic_type_or_an_enum_legal(
        self, annotation, advice
    ):
        message = refusal(
            annotation, field(converter=make_coupon, serializer=dump_coupon)
        )
        assert advice in message

    @pytest.mark.parametrize("option", ["max_length", "min_length"])
    def test_a_length_option_is_refused(self, option):
        message = refusal(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, **{option: 5}),
        )
        assert f"declares `{option}`" in message

    def test_an_identifier_is_refused(self):
        message = refusal(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, identifier=True),
        )
        assert "An identifier is annotated `str`, `int` or `uuid.UUID`" in message

    @pytest.mark.parametrize("annotation", ["list", "single"])
    def test_either_option_on_a_child_entity_names_the_field(self, annotation):
        class OrderItem(Entity):
            sku: str

        children = list[OrderItem] if annotation == "list" else OrderItem | None
        for option, value in (("converter", make_coupon), ("serializer", dump_coupon)):
            message = refusal(children, field(**{option: value}))
            assert f"holds a child entity and declares `{option}`" in message

    def test_a_mixin_annotation_with_neither_option_is_refused(self):
        class Discounted:
            coupon: CouponCode

        with pytest.raises(IncorrectUsageError, match="coupon"):
            type("Basket", (Discounted, Aggregate), {"__module__": __name__})


class TestConversion:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Voucher)
        test_domain.init(traverse=False)

    def test_a_passed_value_converts(self):
        assert Order(number="1", coupon="SAVE10").coupon == CouponCode("SAVE10")

    def test_an_assigned_value_converts(self):
        order = Order(number="1")
        order.coupon = "SAVE10"
        assert order.coupon == CouponCode("SAVE10")

    def test_an_instance_and_none_never_reach_the_converter(self, held):
        calls: list[Any] = []

        def counting(value: Any) -> CouponCode:
            calls.append(value)
            return CouponCode(value)

        cls = held(
            declare(
                CouponCode | None,
                field(default=None, converter=counting, serializer=dump_coupon),
            )
        )
        code = CouponCode("SAVE10")
        assert cls(coupon=code).coupon is code
        assert cls(coupon=None).coupon is None
        assert cls().coupon is None
        assert calls == []
        assert cls(coupon="SAVE20").coupon == CouponCode("SAVE20")
        assert calls == ["SAVE20"]

    def test_a_value_error_is_keyed_by_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Order(number="1", coupon="bad")
        assert list(exc.value.messages) == ["coupon"]
        assert "coupon codes are upper case" in exc.value.messages["coupon"][0]

    def test_a_value_error_on_assignment_is_keyed_by_the_field(self):
        order = Order(number="1", coupon="SAVE10")
        with pytest.raises(ValidationError) as exc:
            order.coupon = "bad"
        assert list(exc.value.messages) == ["coupon"]
        assert order.coupon == CouponCode("SAVE10")

    def test_a_result_of_another_type_is_keyed_by_the_field(self, held):
        cls = held(declare(CouponCode, field(converter=str, serializer=dump_coupon)))
        with pytest.raises(ValidationError) as exc:
            cls(coupon="SAVE10")
        assert list(exc.value.messages) == ["coupon"]
        assert (
            "`str` returned `str`, not `CouponCode`"
            in (exc.value.messages["coupon"][0])
        )

    def test_a_type_error_from_the_converter_escapes(self, held):
        def strict(value: Any) -> CouponCode:
            raise TypeError("text only")

        cls = held(declare(CouponCode, field(converter=strict, serializer=dump_coupon)))
        with pytest.raises(TypeError, match="text only"):
            cls(coupon="SAVE10")

    def test_none_on_a_required_field_never_reaches_the_converter(self, held):
        # ``CouponCode(None)`` builds an instance, so the converter would hide it.
        cls = held(
            declare(CouponCode, field(converter=CouponCode, serializer=dump_coupon))
        )
        refused = {"coupon": ["Input should be a valid CouponCode"]}
        with pytest.raises(ValidationError) as exc:
            cls(coupon=None)
        assert exc.value.messages == refused

        item = cls(coupon="SAVE10")
        with pytest.raises(ValidationError) as exc:
            item.coupon = None
        assert exc.value.messages == refused
        assert item.coupon == CouponCode("SAVE10")

    def test_none_as_an_item_never_reaches_the_converter(self, held):
        cls = held(declare(list[ParsedCoupon]))
        with pytest.raises(ValidationError) as exc:
            cls(coupon=["SAVE10", None])
        assert exc.value.messages == {
            "coupon": ["item 1: Input should be a valid CouponCode"]
        }

    def test_none_on_a_required_field_takes_the_required_text(self, held):
        cls = held(
            declare(
                CouponCode,
                field(
                    converter=CouponCode,
                    serializer=dump_coupon,
                    error_messages={"required": "Enter a coupon"},
                ),
            )
        )
        with pytest.raises(ValidationError) as exc:
            cls(coupon=None)
        assert exc.value.messages == {"coupon": ["Enter a coupon"]}

    def test_a_missing_required_field_is_refused(self):
        with pytest.raises(ValidationError) as exc:
            Voucher()
        assert exc.value.messages == {"coupon": ["is required"]}

    def test_a_validator_receives_the_instance(self, held):
        seen: list[Any] = []
        cls = held(
            declare(
                CouponCode,
                field(
                    converter=make_coupon,
                    serializer=dump_coupon,
                    validators=[seen.append],
                ),
            )
        )
        cls(coupon="SAVE10")
        assert seen
        assert all(value == CouponCode("SAVE10") for value in seen)

    @pytest.mark.parametrize("raw", ["SAVE10", CouponCode("SAVE10")])
    def test_a_default_is_held_as_an_instance(self, held, raw):
        cls = held(
            declare(
                CouponCode,
                field(default=raw, converter=make_coupon, serializer=dump_coupon),
            )
        )
        assert cls().coupon == CouponCode("SAVE10")

    def test_a_default_the_converter_refuses_is_refused(self):
        with pytest.raises(IncorrectUsageError) as exc:
            declare(
                CouponCode,
                field(default="bad", converter=make_coupon, serializer=dump_coupon),
            )
        assert "`coupon` has the default `'bad'`" in str(exc.value)
        assert "coupon codes are upper case" in str(exc.value)

    def test_a_subclass_of_str_keeps_its_own_text(self, held):
        class Tag(str):
            __slots__ = ()

        def dump_tag(tag: Tag) -> str:
            return str(tag)

        cls = held(declare(Tag, field(converter=Tag, serializer=dump_tag)))
        assert type(cls(coupon="<b>x</b>").coupon) is Tag
        assert cls(coupon="<b>x</b>").coupon == "<b>x</b>"
        assert cls(coupon="").coupon == ""

    def test_a_converter_with_no_hash_works(self, held):
        class Maker:
            __hash__ = None  # type: ignore[assignment]

            def __call__(self, value: Any) -> CouponCode:
                return CouponCode(value)

        cls = held(
            declare(
                CouponCode | None,
                field(default=None, converter=Maker(), serializer=dump_coupon),
            )
        )
        assert cls(coupon="SAVE10").coupon == CouponCode("SAVE10")

    @pytest.mark.parametrize("base", [Command, Event, ValueObject, Entity, Projection])
    def test_every_element_converts(self, held, base):
        namespace: dict[str, Any] = {
            "__annotations__": {"key": str, "coupon": CouponCode},
            "__module__": __name__,
            "coupon": field(converter=make_coupon, serializer=dump_coupon),
        }
        if base in (Entity, Projection):
            namespace["key"] = field(identifier=True, max_length=20)
        options = {} if base in (ValueObject, Projection) else {"part_of": Order}
        cls = held(type("Basket", (base,), namespace, **options))
        element = cls(key="1", coupon="SAVE10")
        assert element.coupon == CouponCode("SAVE10")
        assert element.to_dict()["coupon"] == "SAVE10"


class TestBounds:
    @pytest.fixture
    def bounded(self, held):
        def build(**bounds: Any) -> type:
            return held(
                declare(
                    CouponCode,
                    field(
                        converter=make_coupon, serializer=dump_coupon_number, **bounds
                    ),
                )
            )

        return build

    @pytest.mark.parametrize(
        "bounds",
        [{"min_value": 10}, {"max_value": 10}, {"greater_than": 9}, {"less_than": 11}],
    )
    def test_a_value_inside_the_bound_is_accepted(self, bounded, bounds):
        assert bounded(**bounds)(coupon="SAVE10").coupon == CouponCode("SAVE10")

    @pytest.mark.parametrize(
        "bounds",
        [{"min_value": 11}, {"max_value": 9}, {"greater_than": 10}, {"less_than": 10}],
    )
    def test_a_value_outside_the_bound_is_keyed_by_the_field(self, bounded, bounds):
        cls = bounded(**bounds)
        for value in ("SAVE10", CouponCode("SAVE10")):
            with pytest.raises(ValidationError) as exc:
                cls(coupon=value)
            assert list(exc.value.messages) == ["coupon"]
            assert str(next(iter(bounds.values()))) in exc.value.messages["coupon"][0]

    @pytest.mark.parametrize("mode", ["validation", "serialization"])
    @pytest.mark.parametrize(
        "bounds",
        [{"min_value": 1, "max_value": 5}, {"greater_than": 1, "less_than": 5}],
    )
    def test_the_json_schema_holds_the_bounds_of_a_plain_field(self, mode, bounds):
        def shown(annotation: Any, **options: Any) -> Any:
            cls = declare(annotation, field(**options, **bounds))
            return cls.model_json_schema(mode=mode)["properties"]["coupon"]

        converted = shown(
            CouponCode, converter=make_coupon, serializer=dump_coupon_number
        )
        assert converted == shown(int)
        assert 5 in converted.values()

    def test_an_infinite_bound_is_keyed_by_the_option(self):
        def dump_amount(coupon: CouponCode) -> Decimal:
            return Decimal(coupon.number)

        with pytest.raises(ValidationError) as exc:
            declare(
                CouponCode,
                field(
                    converter=make_coupon,
                    serializer=dump_amount,
                    max_value="Infinity",
                ),
            )
        assert list(exc.value.messages) == ["max_value"]


class Tagged:
    coupon: CouponCode | None = field(
        default=None, converter=make_coupon, serializer=dump_coupon
    )


class TestInheritance:
    def test_a_mixin_field_converts(self, held):
        class Basket(Tagged, Aggregate):
            number: str = field(max_length=5)

        basket = held(Basket)(number="1", coupon="SAVE10")
        assert basket.coupon == CouponCode("SAVE10")
        assert basket.to_dict()["coupon"] == "SAVE10"

    def test_a_subclass_keeps_the_field(self, held):
        class Rush(Order):
            fee: int

        rush = held(Rush)(number="1", fee=1, coupon="SAVE10")
        assert rush.coupon == CouponCode("SAVE10")
        assert rush.to_dict()["coupon"] == "SAVE10"

    @pytest.mark.parametrize("base", ["Order", "Voucher", "Shipment"])
    @pytest.mark.parametrize("default", ["RUSH10", CouponCode("RUSH10")])
    def test_a_subclass_that_replaces_the_default_keeps_both_options(
        self, held, base, default
    ):
        parent = {"Order": Order, "Voucher": Voucher, "Shipment": Shipment}[base]
        rush = held(
            type("Rush", (parent,), {"__module__": __name__, "coupon": default})
        )
        values = {"number": "1"} if parent is Order else {}
        assert rush(**values).coupon == CouponCode("RUSH10")
        assert rush(**values).to_dict()["coupon"] == "RUSH10"
        assert rush(**values, coupon="SAVE10").coupon == CouponCode("SAVE10")

    @pytest.mark.parametrize("parent", [Order, Voucher])
    def test_a_subclass_that_declares_the_field_again_takes_an_instance_default(
        self, held, parent
    ):
        class Rush(parent):
            coupon: CouponCode = field(
                default=CouponCode("RUSH10"),
                converter=make_coupon,
                serializer=dump_coupon,
            )

        held(Rush)
        values = {"number": "1"} if parent is Order else {}
        assert Rush(**values).coupon == CouponCode("RUSH10")
        assert Rush(**values).to_dict()["coupon"] == "RUSH10"
        assert Rush(**values, coupon="SAVE10").coupon == CouponCode("SAVE10")

    def test_a_bare_annotation_over_a_mixin_field_is_refused(self):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Basket",
                (Tagged, Aggregate),
                {"__module__": __name__, "__annotations__": {"coupon": CouponCode}},
            )
        assert "`coupon` of `Basket`" in str(exc.value)
        assert "field(converter=..., serializer=...)" in str(exc.value)

    def test_a_mixin_default_over_a_converted_field_converts(self, held):
        class Defaults:
            coupon = "RUSH10"

        rush = held(type("Rush", (Defaults, Voucher), {"__module__": __name__}))
        assert rush().coupon == CouponCode("RUSH10")
        assert rush().to_dict()["coupon"] == "RUSH10"
        assert rush(coupon="SAVE10").coupon == CouponCode("SAVE10")

    def test_a_default_in_the_body_over_a_mixin_field_converts(self, held):
        rush = held(
            type(
                "Rush", (Tagged, Aggregate), {"__module__": __name__, "coupon": "RUSH1"}
            )
        )
        assert rush().coupon == CouponCode("RUSH1")
        assert rush().to_dict()["coupon"] == "RUSH1"

    def test_a_quoted_annotation_converts(self, test_domain):
        class Basket(Aggregate):
            coupon: "LateCode | None" = field(
                default=None, converter=make_late, serializer=dump_late
            )

        test_domain.register(Basket)
        test_domain.init(traverse=False)
        basket = Basket(coupon="x")
        assert basket.coupon == LateCode("x")
        assert basket.to_dict()["coupon"] == "x"

    def test_an_annotation_that_resolves_later_converts(self, test_domain, monkeypatch):
        cls = declare("NamedLater", field(converter=make_late, serializer=dump_late))
        test_domain.register(cls)
        monkeypatch.setitem(globals(), "NamedLater", LateCode)
        test_domain.init(traverse=False)
        assert cls(coupon="x").coupon == LateCode("x")
        assert cls(coupon="x").to_dict()["coupon"] == "x"


class LateCode:
    def __init__(self, code: str) -> None:
        self.code = code

    def __eq__(self, other: object) -> bool:
        return isinstance(other, LateCode) and other.code == self.code

    __hash__ = None  # type: ignore[assignment]


def make_late(value: Any) -> LateCode:
    return LateCode(value)


def dump_late(code: LateCode) -> str:
    return code.code


class Shipment(Aggregate):
    coupon: Coupon


class Invoice(Aggregate):
    coupon: DescribedCoupon | None = field(default=None)


class Bundle(Aggregate):
    codes: list[Coupon]
    distinct: set[Coupon] = field(default_factory=set)
    by_name: dict[str, Coupon] = field(default_factory=dict)


class TestSharedTypes:
    def test_each_aggregate_converts(self, held):
        held(Shipment)
        held(Invoice)
        assert Shipment(coupon="SAVE10").coupon == CouponCode("SAVE10")
        assert Invoice(coupon="SAVE10").coupon == CouponCode("SAVE10")
        assert Invoice(coupon="SAVE10").to_dict()["coupon"] == "SAVE10"
        assert fields(Invoice)["coupon"].description == "A discount code"

    def test_a_refused_item_is_keyed_by_the_field(self, held):
        held(Bundle)
        with pytest.raises(ValidationError) as exc:
            Bundle(codes=["bad"])
        assert exc.value.messages == {"codes": ["item 0: coupon codes are upper case"]}

    def test_layered_shared_types_supply_one_option_each(self, held):
        cls = held(declare(LayeredCoupon))
        assert cls(coupon="SAVE10").coupon == CouponCode("SAVE10")
        assert cls(coupon="SAVE10").to_dict()["coupon"] == 10

    def test_a_field_supplies_the_option_its_shared_type_leaves_out(self, held):
        cls = held(declare(CouponWithoutSerializer, field(serializer=dump_coupon)))
        assert cls(coupon="SAVE10").to_dict()["coupon"] == "SAVE10"

    def test_collections_save_and_reload(self, test_domain):
        test_domain.register(Bundle)
        test_domain.init(traverse=False)
        bundle = Bundle(
            codes=["SAVE20", "SAVE10"],
            distinct={"SAVE20", "SAVE10"},
            by_name={"a": "SAVE10"},
        )
        assert bundle.codes == [CouponCode("SAVE20"), CouponCode("SAVE10")]
        repo = test_domain.repository_for(Bundle)
        repo.add(bundle)
        loaded = repo.get(bundle.id)
        assert loaded.codes == [CouponCode("SAVE20"), CouponCode("SAVE10")]
        assert loaded.distinct == {CouponCode("SAVE20"), CouponCode("SAVE10")}
        assert loaded.by_name == {"a": CouponCode("SAVE10")}
        stored = loaded.to_dict()
        assert stored["codes"] == ["SAVE20", "SAVE10"]
        assert stored["distinct"] == ["SAVE10", "SAVE20"]
        assert stored["by_name"] == {"a": "SAVE10"}

    def test_items_filter_by_instance_and_by_stored_value(self, test_domain):
        test_domain.register(Bundle)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Bundle)
        repo.add(Bundle(codes=["SAVE10"], distinct={"SAVE20", "SAVE10"}))
        repo.add(Bundle(codes=["SAVE30"]))
        for filters in (
            {"codes__any": CouponCode("SAVE10")},
            {"codes__contains": [CouponCode("SAVE10")]},
            {"codes__contains": ["SAVE10"]},
            {"codes": [CouponCode("SAVE10")]},
            {"distinct": {CouponCode("SAVE10"), CouponCode("SAVE20")}},
        ):
            found = repo.query.filter(**filters).all().items
            assert [item.codes for item in found] == [[CouponCode("SAVE10")]], filters

    @pytest.mark.parametrize("wrap", [dict, Q], ids=["keyword", "Q"])
    @pytest.mark.parametrize("value", [CouponCode("SAVE10"), "SAVE10"])
    def test_in_takes_whole_dicts(self, test_domain, wrap, value):
        test_domain.register(Bundle)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Bundle)
        repo.add(Bundle(codes=["SAVE10"], by_name={"a": "SAVE10"}))
        repo.add(Bundle(codes=["SAVE30"], by_name={"a": "SAVE30"}))
        predicate = wrap(by_name__in=[{"a": value}])
        query = repo.query
        found = query.filter(**predicate) if wrap is dict else query.filter(predicate)
        assert [item.by_name for item in found.all().items] == [
            {"a": CouponCode("SAVE10")}
        ]


def parse_coupon(value: Any) -> CouponCode:
    if value == "bad":
        raise ValidationError({"code": ["is unknown"]})
    if value == 10:
        raise TypeError("text only")
    return CouponCode(value)


def refuse_to_dump(coupon: CouponCode) -> int:
    raise ValidationError({"code": ["is unknown"]})


type CheckedCoupon = Annotated[
    CouponCode, field(converter=parse_coupon, serializer=dump_coupon)
]


class CouponUse(Projection):
    use_id: str = field(identifier=True, max_length=36)


class TestRefusedDefaults:
    """Checking a static default raises Protean's `ValidationError`."""

    @staticmethod
    def assert_names_the_default(
        error: IncorrectUsageError,
        default: str = "'bad'",
        reason: str = "{'code': ['is unknown']}",
    ) -> None:
        assert str(error) == (
            f"Field `coupon` has the default `{default}`, which the field rejects: "
            f"{reason}. Pass a value the field accepts."
        )
        assert type(error.__cause__) is ValidationError
        assert str(error.__cause__) == reason

    @pytest.mark.parametrize(
        ("base", "keywords"),
        [
            (Aggregate, {}),
            (Entity, {"part_of": Order}),
            (ValueObject, {}),
            (Command, {"part_of": Order}),
            (Event, {"part_of": Order}),
            (Projection, {}),
            (Query, {"part_of": CouponUse}),
            (ProcessManager, {"stream_categories": ["test::order"]}),
        ],
    )
    def test_every_element_names_the_field_at_class_creation(self, base, keywords):
        default = field(default="bad", converter=parse_coupon, serializer=dump_coupon)
        with pytest.raises(IncorrectUsageError) as exc:
            declare(CouponCode, default, base, **keywords)
        self.assert_names_the_default(exc.value)

    @pytest.mark.parametrize(
        ("messages", "reason"),
        [
            (
                {"code": ["is unknown", "is short"], "region": ["is missing"]},
                "{'code': ['is unknown', 'is short'], 'region': ['is missing']}",
            ),
            ("is unknown", "is unknown"),
        ],
        ids=["two-keys", "string"],
    )
    def test_the_reason_is_the_whole_text_of_the_error(self, messages, reason):
        def refuse(value: Any) -> CouponCode:
            raise ValidationError(messages)

        default = field(default="bad", converter=refuse, serializer=dump_coupon)
        with pytest.raises(IncorrectUsageError) as exc:
            declare(CouponCode, default)
        self.assert_names_the_default(exc.value, reason=reason)

    def test_a_value_object_in_a_list(self):
        class Discount(ValueObject):
            percent: int = field(min_value=3)

        default = ({"percent": 1},)
        with pytest.raises(IncorrectUsageError) as exc:
            declare(list[Discount], default)
        self.assert_names_the_default(
            exc.value,
            repr(default),
            "{'percent': ['Input should be greater than or equal to 3']}",
        )

    @pytest.mark.parametrize("place", ["body", "mixin"])
    def test_a_default_over_an_inherited_field(self, place):
        class Basket(Aggregate):
            coupon: CouponCode = field(converter=parse_coupon, serializer=dump_coupon)

        class Defaults:
            coupon = "bad"

        with pytest.raises(IncorrectUsageError) as exc:
            if place == "body":
                type("Rush", (Basket,), {"__module__": __name__, "coupon": "bad"})
            else:
                type("Rush", (Defaults, Basket), {"__module__": __name__})
        self.assert_names_the_default(exc.value)

    @pytest.mark.parametrize(
        ("annotation", "default"),
        [(CheckedCoupon, "bad"), (list[CheckedCoupon], ("bad",))],
        ids=["single", "list"],
    )
    def test_a_shared_type(self, annotation, default):
        with pytest.raises(IncorrectUsageError) as exc:
            declare(annotation, default)
        self.assert_names_the_default(exc.value, repr(default))

    def test_an_annotation_that_resolves_later_raises_at_init(
        self, test_domain, monkeypatch
    ):
        cls = declare(
            "NamedLater",
            field(default="bad", converter=parse_coupon, serializer=dump_coupon),
        )
        test_domain.register(cls)
        monkeypatch.setitem(globals(), "NamedLater", CouponCode)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        self.assert_names_the_default(exc.value)

    def test_a_serializer_of_a_bounded_field(self):
        default = CouponCode("SAVE10")
        with pytest.raises(IncorrectUsageError) as exc:
            declare(
                CouponCode,
                field(
                    default=default,
                    min_value=1,
                    converter=parse_coupon,
                    serializer=refuse_to_dump,
                ),
            )
        self.assert_names_the_default(exc.value, repr(default))

    def test_a_type_error_escapes_class_creation(self):
        with pytest.raises(TypeError, match="text only"):
            declare(
                CouponCode,
                field(default=10, converter=parse_coupon, serializer=dump_coupon),
            )

    def test_an_accepted_default_converts(self, held):
        cls = held(
            declare(
                CouponCode,
                field(default="SAVE10", converter=parse_coupon, serializer=dump_coupon),
            )
        )
        assert cls().coupon == CouponCode("SAVE10")


class TestKeys:
    """A unique or indexed ``str`` needs a ``max_length``, which a converted field cannot take."""

    def test_a_unique_field_stored_as_text_is_refused(self, held):
        cls = declare(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, unique=True),
        )
        with pytest.raises(IncorrectUsageError) as exc:
            held(cls)
        message = str(exc.value)
        assert "`coupon`" in message
        assert "`dump_coupon` stores the field as a `str`" in message
        assert "takes no `max_length`" in message

    def test_an_index_on_a_field_stored_as_text_is_refused(self, held):
        cls = declare(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon),
            indexes=[Index("coupon")],
        )
        with pytest.raises(IncorrectUsageError) as exc:
            held(cls)
        message = str(exc.value)
        assert "`coupon`" in message
        assert "takes no `max_length`" in message

    def test_an_index_includes_a_field_stored_as_text(self, held):
        index = Index("id", include=("coupon",))
        cls = held(
            declare(
                CouponCode,
                field(converter=make_coupon, serializer=dump_coupon),
                indexes=[index],
            )
        )
        assert index in cls.meta_.indexes

    def test_a_unique_field_stored_as_an_integer_refuses_a_duplicate(
        self, test_domain, held
    ):
        cls = held(
            declare(
                CouponCode,
                field(
                    converter=make_coupon_from_number,
                    serializer=dump_coupon_number,
                    unique=True,
                ),
            )
        )
        repo = test_domain.repository_for(cls)
        repo.add(cls(coupon=10))
        repo.add(cls(coupon=11))
        # The serializer returns 10 for this code too.
        with pytest.raises(ValidationError) as exc:
            repo.add(cls(coupon=CouponCode("CODE10")))
        assert list(exc.value.messages) == ["coupon"]
        assert len(repo.query.all().items) == 2


type MaybeCoupon = Annotated[
    CouponCode | None, field(converter=make_coupon, serializer=dump_coupon)
]


class Slots(Aggregate):
    codes: list[MaybeCoupon]
    distinct: set[MaybeCoupon]
    by_name: dict[str, MaybeCoupon]


class TestEmptySlots:
    def test_none_in_a_collection_saves_and_reloads(self, test_domain, held):
        held(Slots)
        slots = Slots(
            codes=["SAVE10", None], distinct=["SAVE10", None], by_name={"a": None}
        )
        repo = test_domain.repository_for(Slots)
        repo.add(slots)
        loaded = repo.get(slots.id)
        assert loaded.codes == [CouponCode("SAVE10"), None]
        assert loaded.distinct == {CouponCode("SAVE10"), None}
        assert loaded.by_name == {"a": None}
        stored = loaded.to_dict()
        assert stored["codes"] == ["SAVE10", None]
        assert set(stored["distinct"]) == {"SAVE10", None}
        assert stored["by_name"] == {"a": None}


class Hidden:
    """A class whose own ``to_dict`` is not its stored form."""

    def __init__(self, value: str) -> None:
        self.value = value

    def to_dict(self) -> dict[str, str]:
        return {"wrong": self.value}


def dump_hidden(hidden: Hidden) -> str:
    return hidden.value


def dump_document(coupon: CouponCode) -> dict[str, Any]:
    return {"code": coupon.code}


def dump_parts(coupon: CouponCode) -> list[Any]:
    return [coupon.code[:4], int(coupon.code[4:])]


def dump_rows(coupon: CouponCode) -> list[dict[str, Any]]:
    return [{"part": coupon.code[:4]}, {"part": coupon.code[4:]}]


def read_rows(value: Any) -> CouponCode:
    return CouponCode("".join(row["part"] for row in value))


def read_parts(value: Any) -> CouponCode:
    if isinstance(value, dict):
        return CouponCode(value["code"])
    return CouponCode("".join(str(part) for part in value))


class Address(ValueObject):
    city: str = field(max_length=20)
    coupon: CouponCode | None = field(
        default=None, converter=make_coupon, serializer=dump_coupon
    )


class Customer(Aggregate):
    name: str = field(max_length=20)
    address: Address | None = field(default=None)
    billing: Address | None = None


class TestSerialization:
    @pytest.fixture
    def orders(self, test_domain):
        test_domain.register(Order)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Order)
        repo.add(Order(number="1", coupon="SAVE10"))
        repo.add(Order(number="2"))
        return repo

    def test_save_and_reload_give_an_equal_instance(self, orders):
        order = orders.query.filter(number="1").all().first
        assert order.coupon == CouponCode("SAVE10")
        assert order.to_dict()["coupon"] == dump_coupon(order.coupon) == "SAVE10"

    def test_a_list_of_json_objects_is_a_stored_type(self, test_domain):
        class Receipt(Aggregate):
            coupon: CouponCode = field(converter=read_rows, serializer=dump_rows)

        test_domain.register(Receipt)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Receipt)
        receipt = Receipt(coupon=CouponCode("SAVE10"))
        repo.add(receipt)
        loaded = repo.get(receipt.id)
        assert loaded.coupon == CouponCode("SAVE10")
        assert loaded.to_dict()["coupon"] == [{"part": "SAVE"}, {"part": "10"}]

    @pytest.mark.parametrize(
        ("filters", "numbers"),
        [
            ({"coupon": CouponCode("SAVE10")}, ["1"]),
            ({"coupon": "SAVE10"}, ["1"]),
            ({"coupon__in": [CouponCode("SAVE10")]}, ["1"]),
            ({"coupon__in": {CouponCode("SAVE10")}}, ["1"]),
            ({"coupon__in": (CouponCode("SAVE10"),)}, ["1"]),
            ({"coupon__in": ["SAVE10"]}, ["1"]),
            ({"coupon__isnull": True}, ["2"]),
            ({"coupon": CouponCode("SAVE20")}, []),
        ],
    )
    def test_filters_match(self, orders, filters, numbers):
        found = orders.query.filter(**filters).all().items
        assert [order.number for order in found] == numbers

    @pytest.mark.parametrize(
        ("predicate", "numbers"),
        [
            (Q(coupon=CouponCode("SAVE10")), ["1"]),
            (Q(coupon=CouponCode("SAVE10")) | Q(number="2"), ["1", "2"]),
            (~Q(coupon__in=[CouponCode("SAVE20")]), ["1", "2"]),
        ],
    )
    def test_a_q_predicate_matches(self, orders, predicate, numbers):
        found = orders.query.filter(predicate).all().items
        assert sorted(order.number for order in found) == numbers

    def test_a_field_reference_passes_through(self, orders):
        orders.add(Order(number="SAVE30", coupon="SAVE30"))
        found = orders.query.filter(coupon=F("number")).all().items
        assert [order.number for order in found] == ["SAVE30"]

    def test_an_update_takes_an_instance(self, orders):
        changed = orders.query.filter(number="2").update(coupon=CouponCode("SAVE40"))
        assert changed == 1
        updated = orders.query.filter(number="2")
        assert updated.all().first.coupon == CouponCode("SAVE40")
        # A record holds the stored form.
        assert [record.coupon for record in updated.only("coupon").all().items] == [
            "SAVE40"
        ]

    def test_the_serializer_receives_only_instances(self, test_domain):
        received: list[Any] = []

        def recording(coupon: CouponCode) -> str:
            received.append(coupon)
            return coupon.code

        cls = declare(
            CouponCode | None,
            field(default=None, converter=make_coupon, serializer=recording),
        )
        test_domain.register(cls)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(cls)
        repo.add(cls(coupon="SAVE10"))
        repo.add(cls())
        assert len(repo.query.filter(coupon=CouponCode("SAVE10")).all().items) == 1
        assert len(repo.query.filter(coupon="SAVE10").all().items) == 1
        assert len(repo.query.filter(coupon__in=[CouponCode("SAVE10")]).all()) == 1
        assert len(repo.query.filter(coupon__isnull=True).all().items) == 1
        assert [row.to_dict()["coupon"] for row in repo.query.all().items].count(
            None
        ) == 1
        assert received
        assert {type(value) for value in received} == {CouponCode}

    def test_a_class_with_its_own_to_dict_goes_through_the_serializer(self, held):
        cls = held(declare(Hidden, field(converter=Hidden, serializer=dump_hidden)))
        assert cls(coupon="x").to_dict()["coupon"] == "x"

    def test_a_stored_value_is_unchanged_by_a_second_serialization(self):
        coupon = fields(Order)["coupon"]
        stored = serialize_custom_value(coupon, CouponCode("SAVE10"))
        assert stored == "SAVE10"
        assert serialize_custom_value(coupon, stored) == "SAVE10"
        assert coupon.as_dict(stored) == "SAVE10"

    def test_the_payload_takes_the_json_form(self, held):
        def make_day(value: Any) -> CouponCode:
            return CouponCode("SAVE10")

        def dump_day(coupon: CouponCode) -> datetime.date:
            return datetime.date(2030, 1, coupon.number)

        cls = held(declare(CouponCode, field(converter=make_day, serializer=dump_day)))
        assert cls(coupon=1).to_dict()["coupon"] == "2030-01-10"
        assert serialize_custom_value(
            fields(cls)["coupon"], CouponCode("SAVE10")
        ) == datetime.date(2030, 1, 10)

    @pytest.mark.parametrize(
        ("serializer", "stored"),
        [(dump_document, {"code": "SAVE10"}), (dump_parts, ["SAVE", 10])],
    )
    def test_a_json_serializer_saves_reloads_and_filters(
        self, test_domain, serializer, stored
    ):
        cls = declare(CouponCode, field(converter=read_parts, serializer=serializer))
        test_domain.register(cls)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(cls)
        repo.add(cls(coupon=stored))
        found = repo.query.filter(coupon=CouponCode("SAVE10")).all().items
        assert [item.coupon for item in found] == [CouponCode("SAVE10")]
        assert found[0].to_dict()["coupon"] == stored

    @pytest.mark.parametrize("name", ["address", "billing"])
    def test_a_field_of_an_embedded_value_object(self, test_domain, name):
        test_domain.register(Customer)
        test_domain.register(Address)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Customer)
        repo.add(Customer(name="a", **{name: Address(city="x", coupon="SAVE10")}))
        repo.add(Customer(name="b"))
        for value in (CouponCode("SAVE10"), "SAVE10"):
            found = repo.query.filter(**{f"{name}__coupon": value}).all().items
            assert [customer.name for customer in found] == ["a"]
            assert getattr(found[0], name).coupon == CouponCode("SAVE10")
        assert found[0].to_dict()[name] == {"city": "x", "coupon": "SAVE10"}

    @pytest.mark.parametrize("mode", ["validation", "serialization"])
    @pytest.mark.parametrize(
        ("serializer", "expected"),
        [(dump_coupon, "string"), (dump_coupon_number, "integer")],
    )
    def test_the_json_schema_describes_the_stored_type(
        self, mode, serializer, expected
    ):
        cls = declare(CouponCode, field(converter=make_coupon, serializer=serializer))
        schema = cls.model_json_schema(mode=mode)
        assert schema["properties"]["coupon"]["type"] == expected


class Purchase(Aggregate, fact_events=True):
    number: str = field(identifier=True, max_length=20)
    coupon: CouponCode = field(converter=make_coupon, serializer=dump_coupon)


class TestProjectedElements:
    def test_a_fact_event_carries_the_serialized_value(self, test_domain):
        test_domain.register(Purchase)
        test_domain.init(traverse=False)
        purchase = Purchase(number="1", coupon="SAVE10")
        fact = Purchase._fact_event_cls(**{**purchase.to_dict(), "_version": 0})
        assert fact.coupon == CouponCode("SAVE10")
        assert fact.payload["coupon"] == "SAVE10"
        rebuilt = Purchase._fact_event_cls(**fact.payload)
        assert rebuilt.coupon == CouponCode("SAVE10")

    def test_a_published_fact_event_rebuilds(self, test_domain):
        test_domain.register(Purchase)
        test_domain.init(traverse=False)
        purchase = Purchase(number="1", coupon="SAVE10")
        test_domain.repository_for(Purchase).add(purchase)
        messages = test_domain.event_store.read(
            f"{Purchase.meta_.stream_category}-fact-{purchase.number}"
        )
        assert len(messages) == 1
        assert messages[0].data["coupon"] == "SAVE10"
        assert messages[0].to_domain_object().coupon == CouponCode("SAVE10")

    @pytest.mark.parametrize("source", [Voucher, Order])
    def test_value_object_from_entity_converts_and_serializes(self, source):
        copy = _value_object_from_entity(source, exclude={"number"})
        held = copy(coupon="SAVE10")
        assert held.coupon == CouponCode("SAVE10")
        assert held.to_dict()["coupon"] == "SAVE10"

    def test_value_object_from_entity_with_a_unique_field(self):
        source = declare(
            CouponCode,
            field(converter=make_coupon, serializer=dump_coupon, unique=True),
        )
        copy = _value_object_from_entity(source)
        assert copy(coupon="SAVE10").coupon == CouponCode("SAVE10")
        assert copy(coupon="SAVE10").to_dict()["coupon"] == "SAVE10"
        assert copy().coupon is None


class CouponUsed(Event, part_of=Order):
    order_id: str = field(identifier=True)
    code: str


class CouponFlow(ProcessManager, stream_categories=["test::order"]):
    order_id: str = field(identifier=True)
    coupon: CouponCode | None = field(
        default=None, converter=make_coupon, serializer=dump_coupon
    )

    @handle(CouponUsed, start=True, correlate="order_id")
    def on_used(self, event: CouponUsed) -> None:
        self.coupon = event.code


class TestProcessManager:
    def test_the_state_holds_the_serialized_value(self, test_domain):
        test_domain.register(Order)
        test_domain.register(CouponUsed)
        test_domain.register(CouponFlow)
        test_domain.init(traverse=False)
        CouponFlow._handle(CouponUsed(order_id="o1", code="SAVE10"))
        stream = f"{CouponFlow.meta_.stream_category}-o1"
        messages = test_domain.event_store.read(stream)
        assert len(messages) == 1
        assert messages[0].data["state"]["coupon"] == "SAVE10"
        assert CouponFlow._load_or_create("o1", False).coupon == CouponCode("SAVE10")


class TestCallables:
    def test_a_partial_and_a_callable_object_work(self, held):
        cls = held(
            declare(
                CouponCode,
                field(
                    converter=functools.partial(make_coupon, prefix="X"),
                    serializer=CouponDumper(),
                ),
            )
        )
        element = cls(coupon="SAVE10")
        assert element.coupon == CouponCode("XSAVE10")
        assert element.to_dict()["coupon"] == "XSAVE10"


class TestProjectionOrder:
    @staticmethod
    def register_ordered(test_domain, serializer):
        class CouponUse(Projection, order_by=("coupon",)):
            use_id: str = field(identifier=True, max_length=36)
            coupon: CouponCode = field(converter=make_coupon, serializer=serializer)

        test_domain.register(CouponUse)
        test_domain.init(traverse=False)
        return CouponUse

    def test_a_field_stored_as_json_gives_no_sort_order(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            self.register_ordered(test_domain, dump_parts)
        assert "'coupon', a list or dict field" in str(exc.value)

    def test_a_field_stored_as_text_gives_a_sort_order(self, test_domain):
        projection = self.register_ordered(test_domain, dump_coupon)
        assert tuple(projection.meta_.order_by) == ("coupon",)
