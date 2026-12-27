"""An element refuses a field annotation outside the legal field types.

It raises when Python creates the class, and names the class, the field and the
form to write.
"""

import dataclasses
import datetime
import decimal
import enum
import importlib
import re
import runpy
import typing
import uuid
from ipaddress import IPv4Address
from typing import Annotated, Any, ClassVar, Final, Literal, NewType, Optional, Self

import pytest
from annotated_types import Ge, Gt
from pydantic import AfterValidator, EmailStr, Field, HttpUrl, conint

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    HasMany,
    Identifier,
    List,
    String,
    ValueObject,
    field,
)
from protean.fields.embedded import _DescriptorRefusesDict, _RefusesDict
from protean.utils.class_form import FRAMEWORK_BUILT
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields

from . import deferred_legal_annotations as deferred

INF = float("inf")
ENUM_VALUES = "Write an Enum whose values are all `str` or all `int`."


class Color(enum.Enum):
    RED = "RED"
    BLUE = "BLUE"


class Priority(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Size(enum.StrEnum):
    SMALL = "S"
    LARGE = "L"


class MixedValues(enum.Enum):
    TEXT = "a"
    NUMBER = 1


class BoolValues(enum.Enum):
    ON = True
    OFF = False


class FloatValues(enum.Enum):
    HALF = 1.5
    ONE = 2.5


class NoneValue(enum.Enum):
    INITIAL = None
    STARTED = "STARTED"


class NoValues(enum.Enum):
    pass


class OnlyZero(enum.IntFlag):
    NONE = 0


class Money(BaseValueObject):
    amount: float


class Cash(BaseValueObject):
    kind: str


class Card(BaseValueObject):
    kind: str


class LineItem(BaseEntity):
    sku: str


class Warehouse(BaseAggregate):
    name: str


class Sku(str):
    pass


type SkuAlias = str

type Many[T] = list[T]

SkuType = NewType("SkuType", str)


def _declare(annotation: Any, base: type = BaseAggregate, **namespace: Any) -> type:
    """Create a class named ``Order`` whose field ``value`` holds ``annotation``."""
    if base is BaseProjection:
        namespace.setdefault("key", Identifier(identifier=True))
    return type(
        "Order",
        (base,),
        {"__module__": __name__, "__annotations__": {"value": annotation}, **namespace},
    )


def _refusal(annotation: Any, base: type = BaseAggregate, **namespace: Any) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        _declare(annotation, base, **namespace)
    return str(exc.value)


ELEMENT_BASES = [
    BaseAggregate,
    BaseEntity,
    BaseValueObject,
    BaseCommand,
    BaseEvent,
    BaseProjection,
    BaseQuery,
    BaseProcessManager,
]


@pytest.mark.parametrize("base", ELEMENT_BASES, ids=lambda b: b.__name__)
class TestEveryElementKind:
    def test_a_bare_dict_raises_with_the_class_field_and_form(self, base):
        message = _refusal(dict, base)

        assert "Field `value` of `Order`" in message
        assert "`dict[str, Any]`" in message

    def test_a_legal_field_builds_the_class(self, base):
        cls = _declare(int | None, base, value=None)

        assert "value" in declared_fields(cls)


SCALARS = [
    str,
    int,
    float,
    bool,
    decimal.Decimal,
    datetime.date,
    datetime.datetime,
    datetime.time,
    datetime.timedelta,
    bytes,
    uuid.UUID,
]

LEGAL = [
    *SCALARS,
    *[scalar | None for scalar in SCALARS],
    Color,
    Color | None,
    Priority,
    Size,
    Money,
    Money | None,
    LineItem,
    LineItem | None,
    Annotated[Money, _RefusesDict()],
    list[str | None],
    set[Color],
    set[Priority],
    dict[str, Money],
    dict[str, int | None],
    list[LineItem],
    list[Money],
    SkuAlias,
    SkuAlias | None,
    list[SkuAlias],
    Optional[int],  # noqa: UP045 - Optional is the case under test
    typing.List[int],  # noqa: UP006 - typing.List is the case under test
    typing.List[Any],  # noqa: UP006 - typing.List is the case under test
    dict[str, Any],
    list[Any],
    list[dict[str, Any]],
    dict[str, Any] | list[Any],
    dict[str, Any] | None,
    list[Any] | None,
    list[dict[str, Any]] | None,
    dict[str, Any] | list[Any] | None,
    "MissingName",
]


def _test_id(annotation) -> str:
    # pytest-xdist needs the same test ids in every worker, and an object's
    # default repr carries its memory address.
    return re.sub(r" at 0x[0-9a-f]+", "", repr(annotation))


@pytest.mark.parametrize("annotation", LEGAL, ids=_test_id)
def test_a_legal_annotation_builds_the_class(annotation):
    assert _declare(annotation).__name__ == "Order"


REFUSED = [
    (dict, "`dict[str, T]`, or `dict[str, Any]` for free-form JSON"),
    (list, "`list[T]`, or `list[Any]` for free-form JSON"),
    (typing.List, "`list[T]`, or `list[Any]`"),  # noqa: UP006 - typing.List is the case under test
    (set, "`set[T]`"),
    (Any, "`dict[str, Any] | list[Any]` for free-form JSON"),
    (Any | None, "`dict[str, Any] | list[Any]` for free-form JSON"),
    (int | Any, "`dict[str, Any] | list[Any]` for free-form JSON"),
    (list[int] | Any, "`dict[str, Any] | list[Any]` for free-form JSON"),
    (list[Any | None], "`dict[str, Any] | list[Any]` for free-form JSON"),
    (dict[str, list[Any]], "A collection does not hold a collection"),
    (list[object], "legal field type. Declare a value object"),
    (frozenset[int], "`set[T]`"),
    (tuple[int, int], "`list[T]`, or declare a value object for a fixed set"),
    (int | str, "A field holds one type"),
    (int | str | None, "A field holds one type"),
    (Money | str, "A field holds one type"),
    (Cash | Card, "A field holds one type"),
    (list[int | str], "A field holds one type"),
    (Literal["a", "b"], "`field(choices=[...])`"),
    (Literal[1] | Literal["a"], "A field holds one type"),  # noqa: PYI030 - the union of two Literals is the case under test
    (EmailStr, "Write `str`"),
    (HttpUrl, "Write `str`"),
    (SkuType, "Write the base type, `str`"),
    (Sku, "legal field type. Declare a value object"),
    (IPv4Address, "legal field type. Declare a value object"),
    (Annotated[int, Field(gt=0)], "`field(...)`"),
    (Annotated[str, Field(max_length=10)], "`field(...)`"),
    (Annotated[float, Field(le=INF)], "`field(...)`"),
    (Annotated[float, Field(lt=INF)], "`field(...)`"),
    (Annotated[float, Field(ge=float("nan"))], "`field(...)`"),
    (Annotated[float, Field(gt=-INF)], "`field(...)`"),
    (Annotated[int, Field(le=decimal.Decimal("1E+10000"))], "`field(...)`"),
    (Annotated[float, Gt(INF), Ge(0)], "`field(...)`"),
    (Annotated[float, Field(lt=float("nan"), le=1.5)], "`field(...)`"),
    (Annotated[float, Field(le=1.5)], "`field(...)`"),
    (Annotated[decimal.Decimal, AfterValidator(abs)], "`field(...)`"),
    (Annotated[decimal.Decimal, {"scale": 2}], "`field(...)`"),
    (
        Annotated[Money, Field(description="Cost")],
        "`field(...)`",
    ),
    (
        Annotated[Cash | Card, Field(discriminator="kind")],
        "A field holds one type",
    ),
    (
        Annotated[int | str, Field(json_schema_extra={"identifier": True})],
        "A field holds one type",
    ),
    (Annotated[dict, Field(default_factory=dict)], "`dict[str, T]`"),
    (conint(gt=0), "`field(...)`"),
    (list[list[int]], "A collection does not hold a collection"),
    (dict[str, list[int]], "A collection does not hold a collection"),
    (set[frozenset[int]], "A collection does not hold a collection"),
    (dict[int, str], "A dict's key is `str`"),
    (set[LineItem], "A collection of child entities is a list. Write `list[LineItem]`"),
    (
        dict[str, LineItem],
        "A collection of child entities is a list. Write `list[LineItem]`",
    ),
    (list[LineItem | None], "holds no `None`. Write `list[LineItem]`"),
    (MixedValues, f"The values of `MixedValues` mix types. {ENUM_VALUES}"),
    (BoolValues, f"The values of `BoolValues` are `bool`. {ENUM_VALUES}"),
    (FloatValues, f"The values of `FloatValues` are `float`. {ENUM_VALUES}"),
    (NoneValue, f"The values of `NoneValue` mix types. {ENUM_VALUES}"),
    (NoValues, f"`NoValues` has no members. {ENUM_VALUES}"),
    (list[MixedValues], f"The values of `MixedValues` mix types. {ENUM_VALUES}"),
    (list[BoolValues], f"The values of `BoolValues` are `bool`. {ENUM_VALUES}"),
    (list[FloatValues], f"The values of `FloatValues` are `float`. {ENUM_VALUES}"),
    (set[FloatValues], f"The values of `FloatValues` are `float`. {ENUM_VALUES}"),
    (dict[str, Any] | list[int], "A field holds one type"),
    (dict[str, int] | list[Any], "A field holds one type"),
    (dict[str, Any] | list[Any] | int, "A field holds one type"),
    (dict[int, Any], "A dict's key is `str`"),
    (dict[str], "legal field type. Write `dict[str, T]`."),
    (dict[str, int, int], "legal field type. Write `dict[str, T]`."),
    (list[int, str], "legal field type. Write `list[T]`."),
    (set[int, str], "legal field type. Write `set[T]`."),
    (None, "Write the type of the value, with `| None`"),
    (Final[int], "Write the type, `int`, without `Final`."),
    (dataclasses.InitVar[int], "Write the type, `int`, without `InitVar`."),
    (Self, "legal field type. Write the type the field holds."),
    (Many[int], "Write the alias's value, `list[T]`, on the field."),
    (Many, "Write the alias's value, `list[T]`, on the field."),
    (
        list[SkuAlias | None],
        (
            "Use the shared type `SkuAlias` alone, with `| None`, as the item of "
            "a `list` or a `set`, or as the value of a `dict`, in a field the "
            "element class declares."
        ),
    ),
    (
        Annotated[tuple[int, int], _DescriptorRefusesDict()],
        "`list[T]`, or declare a value object for a fixed set",
    ),
    (
        Annotated[tuple[int, int], _RefusesDict()],
        "`list[T]`, or declare a value object for a fixed set",
    ),
    (
        Annotated[LineItem, _RefusesDict(), Field(description="Item")],
        "Write `LineItem` and state its rules in `field(...)`.",
    ),
    (
        Annotated[LineItem, Field(description="Item")],
        "Write `LineItem` and state its rules in `field(...)`.",
    ),
]


@pytest.mark.parametrize(
    ("annotation", "advice"), REFUSED, ids=[_test_id(a) for a, _ in REFUSED]
)
def test_a_refused_annotation_names_the_form_to_write(annotation, advice):
    message = _refusal(annotation)

    assert message.startswith("Field `value` of `Order` is annotated")
    assert advice in message


def test_a_flag_with_only_a_zero_member_builds_the_class():
    assert _declare(OnlyZero).__name__ == "Order"


class TestPydanticFieldDefault:
    def test_a_field_default_raises(self):
        message = _refusal(str, value=Field(max_length=10))

        assert "Field `value` of `Order` has a Pydantic `Field(...)` default" in message
        assert "`field(...)`" in message

    def test_an_identifier_field_default_raises(self):
        message = _refusal(str, value=Field(json_schema_extra={"identifier": True}))

        assert "Pydantic `Field(...)` default" in message

    def test_a_field_default_on_a_value_object_names_the_field_call(self):
        message = _refusal(Money | None, value=Field(default=None))

        assert "state its rules in `field(...)`" in message

    def test_a_field_default_on_an_optional_entity_keeps_none(self):
        message = _refusal(LineItem | None, value=Field(default=None))

        assert "Write `LineItem | None` and state its rules in `field(...)`." in message

    def test_a_field_default_on_an_aggregate_names_the_identifier(self):
        message = _refusal(Warehouse | None, value=Field(default=None))

        assert "holds another aggregate only by its identifier" in message

    def test_an_auto_generated_marker_on_another_name_raises(self):
        message = _refusal(
            set[int], value=Field(json_schema_extra={"_auto_generated": True})
        )

        assert "Pydantic `Field(...)` default" in message

    def test_a_field_default_on_a_value_object_descriptor_raises(self):
        with pytest.raises(IncorrectUsageError, match="Pydantic `Field"):

            class Shipment(BaseValueObject):
                cost: ValueObject(Money) = Field(None, alias="cost")

    def test_a_field_default_on_a_field_declaration_annotation_raises(self):
        with pytest.raises(IncorrectUsageError, match="Pydantic `Field"):

            class Order(BaseAggregate):
                name: String(required=True) = Field(default="x", alias="n")


class TestRefusedAnnotationWithAFieldDefault:
    def test_a_none_default_on_a_refused_annotation_names_the_type(self):
        message = _refusal(tuple[int, int], value=field(default=None))

        assert "`list[T]`" in message

    def test_a_pydantic_default_on_a_refused_annotation_names_the_type(self):
        message = _refusal(tuple[int, int], value=Field(default=None))

        assert "`list[T]`" in message

    def test_a_field_call_on_a_refused_annotated_names_the_type(self):
        message = _refusal(Annotated[dict, Field(default_factory=dict)], value=field())

        assert "`dict[str, T]`" in message

    def test_a_private_name_with_field_keeps_the_field_message(self):
        with pytest.raises(IncorrectUsageError, match="`field\\(\\)`"):

            class Order(BaseAggregate):
                _cache: dict = field()

    def test_a_class_variable_with_field_keeps_the_field_message(self):
        with pytest.raises(IncorrectUsageError, match="ClassVar"):

            class Order(BaseAggregate):
                cache: ClassVar[dict] = field()


class TestQuotedAnnotations:
    @pytest.mark.parametrize(
        "annotation",
        [
            'Annotated[str, Field(json_schema_extra={"identifier": True})]',
            "Annotated[str, Field(json_schema_extra={'identifier': True})]",
        ],
        ids=["double-quoted", "single-quoted"],
    )
    def test_an_identifier_in_a_quoted_annotated_raises(self, annotation):
        with pytest.raises(IncorrectUsageError, match="`code` of `Shop`"):

            class Shop(BaseEntity):
                __annotations__ = {"code": annotation}

    def test_a_tuple_raises_under_deferred_annotations(self):
        with pytest.raises(IncorrectUsageError, match="`pair` of `Reading`"):
            deferred.declare_a_tuple_field()

    def test_a_name_local_to_a_function_passes(self):
        assert deferred.declare_a_list_of_a_local_entity().__name__ == "Order"

    def test_a_child_entity_declared_after_the_aggregate_passes(self):
        assert deferred.declare_an_entity_after_its_aggregate().__name__ == "Order"

    def test_a_quoted_collection_item_is_judged_once_it_resolves(self):
        message = _refusal(list["tuple[int, int]"])

        assert "A collection does not hold a collection" in message

    def test_a_quoted_item_in_a_typing_generic_is_judged_once_it_resolves(self):
        message = _refusal(typing.List["tuple[int, int]"])  # noqa: UP006 - typing.List is the case under test

        assert "A collection does not hold a collection" in message

    def test_a_quoted_child_entity_as_a_dict_value_raises(self):
        message = _refusal(dict[str, "LineItem"])

        assert "A collection of child entities is a list" in message

    def test_a_quoted_child_entity_in_a_list_builds(self):
        assert _declare(list["LineItem"]).__name__ == "Order"


class TestSkippedNames:
    def test_the_subclass_path_skips_names_that_are_not_author_types(self):
        class Budget(BaseAggregate):
            _cache: dict
            _map: ClassVar[dict[str, Any]] = {}
            name = String()
            label: String(max_length=10)
            cost: ValueObject(Money)

        assert set(declared_fields(Budget)) == {"id", "name", "label", "cost"}

    def test_the_decorator_path_skips_names_that_are_not_author_types(
        self, test_domain
    ):
        @test_domain.aggregate
        class Budget:
            _cache: dict
            _map: ClassVar[dict[str, Any]] = {}
            name = String()
            cost: ValueObject(Money)

        test_domain.init(traverse=False)

        assert set(declared_fields(Budget)) == {"id", "name", "cost"}

    def test_a_refused_field_beside_skipped_names_still_raises(self):
        with pytest.raises(IncorrectUsageError, match="`notes` of `Budget`"):

            class Budget(BaseAggregate):
                _cache: dict
                name = String()
                notes: dict


class _Settable:
    def __get__(self, instance, owner):
        return {}

    def __set__(self, instance, value):
        pass


class TestDescriptorDefaults:
    def test_a_refused_annotation_with_a_plain_descriptor_raises(self):
        message = _refusal(dict, value=_Settable())

        assert "`dict[str, T]`" in message

    def test_a_field_function_default_skips_the_annotation(self):
        class Budget(BaseAggregate):
            notes: dict = String()
            lines: list = HasMany("Line")

        assert {"notes", "lines"} <= set(declared_fields(Budget))


class _Tagged:
    tags: dict


class _Bounded:
    count: int = Field(default=1, gt=0)


class _Nested:
    rows: list[list[int]]


class _Annotated:
    count: Annotated["int", Field(ge=5)] = 1


class _Labelled:
    label: str = "draft"
    _cache: dict = {}
    registry: ClassVar[dict] = {}


class TestMixins:
    @pytest.mark.parametrize(
        ("mixin", "message"),
        [
            (_Tagged, "Field `tags` of `_Tagged` is annotated `dict`"),
            (_Bounded, "Field `count` of `_Bounded` has a Pydantic `Field(...)`"),
            (_Nested, "Field `rows` of `_Nested` is annotated `list[list[int]]`"),
            (_Annotated, "Field `count` of `_Annotated` is annotated `Annotated["),
        ],
        ids=["dict", "field-default", "nested", "annotated"],
    )
    def test_a_refused_annotation_on_a_plain_mixin_raises(self, mixin, message):
        with pytest.raises(IncorrectUsageError) as exc:
            type("Order", (mixin, BaseAggregate), {"__module__": __name__})

        assert message in str(exc.value)

    def test_a_legal_mixin_builds(self):
        cls = type("Order", (_Labelled, BaseAggregate), {"__module__": __name__})

        assert "label" in cls.model_fields

    def test_a_class_annotation_replaces_the_mixin_annotation(self):
        class Order(_Tagged, BaseAggregate):
            tags: dict[str, str] | None = None

        assert Order.model_fields["tags"].annotation == dict[str, str] | None

    def test_a_subclass_of_an_element_with_a_mixin_builds(self):
        class Base(BaseAggregate, _Labelled):
            name: str

        class Child(Base):
            count: int = 0

        assert "label" in Child.model_fields


class TestValueObjectDescriptors:
    def test_a_command_and_an_event_accept_a_value_object_field(self, test_domain):
        @test_domain.aggregate
        class Account:
            name: str

        @test_domain.command(part_of=Account)
        class Open:
            cost = ValueObject(Money)

        @test_domain.event(part_of=Account)
        class Opened:
            cost = ValueObject(Money)

        test_domain.register(Money)
        test_domain.init(traverse=False)

        assert Open(cost=Money(amount=1.0)).cost == Money(amount=1.0)
        assert Opened(cost=Money(amount=1.0)).cost == Money(amount=1.0)

    def test_a_command_and_an_event_accept_a_required_value_object_field(
        self, test_domain
    ):
        @test_domain.aggregate
        class Account:
            name: str

        @test_domain.command(part_of=Account)
        class Open:
            cost = ValueObject(Money, required=True)
            fee: ValueObject(Money, required=True)

        @test_domain.event(part_of=Account)
        class Opened:
            cost = ValueObject(Money, required=True)
            fee: ValueObject(Money)

        test_domain.register(Money)
        test_domain.init(traverse=False)

        opened = Open(cost=Money(amount=1.0), fee=Money(amount=0.5))
        assert opened.cost == Money(amount=1.0)
        assert opened.fee == Money(amount=0.5)
        assert Opened(cost=Money(amount=2.0)).fee is None

    def test_a_value_object_accepts_each_value_object_field_form(self, test_domain):
        class Route(BaseValueObject):
            origin = ValueObject(Money)
            destination: ValueObject(Money, required=True)
            named = ValueObject("Money")

        test_domain.register(Money)
        test_domain.register(Route)
        test_domain.init(traverse=False)

        route = Route(
            origin=Money(amount=1.0),
            destination=Money(amount=2.0),
            named=Money(amount=3.0),
        )
        assert route.origin == Money(amount=1.0)
        assert route.destination == Money(amount=2.0)
        assert route.named == Money(amount=3.0)

    def test_a_value_object_accepts_a_quoted_value_object_field(self, test_domain):
        class Shipment(BaseValueObject):
            cost = ValueObject("Money")

        test_domain.register(Money)
        test_domain.register(Shipment)
        test_domain.init(traverse=False)

        assert Shipment(cost=Money(amount=2.0)).cost == Money(amount=2.0)


class TestInheritance:
    def test_a_subclass_judges_only_its_own_annotations(self):
        class Base(BaseAggregate):
            name: str = field(max_length=10)

        class Child(Base):
            count: int = 0

        assert {"name", "count"} <= set(declared_fields(Child))

    def test_a_refused_field_on_a_subclass_raises(self):
        class Base(BaseAggregate):
            name: str

        with pytest.raises(IncorrectUsageError, match="`pair` of `Child`"):

            class Child(Base):
                pair: tuple[int, int]


class TestFrameworkBuiltClasses:
    def test_a_class_in_a_protean_module_is_checked(self):
        namespace = {
            "__module__": "protean.utils.shipping",
            "__annotations__": {"pair": tuple[int, int]},
        }

        with pytest.raises(IncorrectUsageError, match="`pair` of `Parcel`"):
            type(BaseAggregate)("Parcel", (BaseAggregate,), namespace)

    def test_a_class_with_the_framework_mark_is_not_checked(self):
        namespace = {
            "__module__": "shop.shipping",
            "__annotations__": {"pair": tuple[int, int]},
            FRAMEWORK_BUILT: True,
        }

        parcel = type(BaseAggregate)("Parcel", (BaseAggregate,), namespace)

        assert "pair" in declared_fields(parcel)

    def test_fact_events_build_for_a_list_field(self, test_domain):
        @test_domain.aggregate(fact_events=True)
        class Ledger:
            tags = List(content_type=String)
            items = HasMany("Entry")

        @test_domain.entity(part_of=Ledger)
        class Entry:
            sku: str

        test_domain.init(traverse=False)

        assert "tags" in declared_fields(Ledger._fact_event_cls)

    def test_a_process_manager_builds_its_transition_event(self, test_domain):
        @test_domain.aggregate
        class Order:
            order_id: str

        @test_domain.event(part_of=Order)
        class OrderPlaced:
            order_id: str

        @test_domain.process_manager(stream_categories=["test::order"])
        class Fulfilment:
            order_id: str | None = None

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_placed(self, event: OrderPlaced) -> None:
                self.order_id = event.order_id

        test_domain.init(traverse=False)

        assert "state" in declared_fields(Fulfilment._transition_event_cls)

    @pytest.mark.parametrize(
        "module",
        [
            "protean.utils.outbox",
            "protean.utils.consume_idempotency",
            "protean.utils.eventing",
        ],
    )
    def test_a_framework_module_imports(self, module):
        # ``run_path`` restores ``sys.modules`` afterwards. A reload would leave
        # new classes behind that break later tests in the same process.
        source = importlib.import_module(module).__file__
        assert runpy.run_path(source, run_name=module)["__name__"] == module


def test_an_aggregate_with_no_declared_identifier_round_trips(test_domain):
    @test_domain.aggregate
    class Customer:
        name: str
        tags: list[str] = field(default_factory=list)

    test_domain.init(traverse=False)

    customer = Customer(name="Ann", tags=["vip"])
    test_domain.repository_for(Customer).add(customer)
    loaded = test_domain.repository_for(Customer).get(customer.id)

    assert loaded.name == "Ann"
    assert loaded.tags == ["vip"]
