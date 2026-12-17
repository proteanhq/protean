"""An element refuses a field annotation outside the legal field types.

It raises when Python creates the class, and names the class, the field and the
form to write.
"""

import datetime
import decimal
import enum
import importlib
import runpy
import typing
import uuid
from ipaddress import IPv4Address
from typing import Annotated, Any, ClassVar, Literal, NewType, Optional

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
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields

from . import deferred_legal_annotations as deferred

INF = float("inf")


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


class Money(BaseValueObject):
    amount: float


class Cash(BaseValueObject):
    kind: str


class Card(BaseValueObject):
    kind: str


class LineItem(BaseEntity):
    sku: str


class Sku(str):
    pass


type SkuAlias = str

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
    list[str | None],
    set[Color],
    set[Priority],
    dict[str, Money],
    dict[str, int | None],
    list[LineItem],
    list[Money],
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


@pytest.mark.parametrize("annotation", LEGAL, ids=repr)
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
    (list[object], "Declare a value object"),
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
    (Sku, "Declare a value object"),
    (IPv4Address, "Declare a value object"),
    (SkuAlias, "Write the alias's value, `str`"),
    (list[SkuAlias], "Write the alias's value, `str`"),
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
    (Annotated[Money, Field(description="Cost")], "`field(...)`"),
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
    (set[LineItem], "Write `list[Item]`"),
    (dict[str, LineItem], "Write `list[Item]`"),
    (list[LineItem | None], "holds no `None`. Write `list[Item]`"),
    (MixedValues, "The values of `MixedValues` mix types"),
    (BoolValues, "The values of `BoolValues` mix types"),
    (FloatValues, "The values of `FloatValues` mix types"),
    (NoneValue, "The values of `NoneValue` mix types"),
    (list[MixedValues], "The values of `MixedValues` mix types"),
    (list[BoolValues], "The values of `BoolValues` mix types"),
    (set[FloatValues], "The values of `FloatValues` mix types"),
]


@pytest.mark.parametrize(
    ("annotation", "advice"), REFUSED, ids=[repr(a) for a, _ in REFUSED]
)
def test_a_refused_annotation_names_the_form_to_write(annotation, advice):
    message = _refusal(annotation)

    assert message.startswith("Field `value` of `Order` is annotated")
    assert advice in message


class TestPydanticFieldDefault:
    def test_a_field_default_raises(self):
        message = _refusal(str, value=Field(max_length=10))

        assert "Field `value` of `Order` has a Pydantic `Field(...)` default" in message
        assert "`field(...)`" in message

    def test_an_identifier_field_default_raises(self):
        message = _refusal(str, value=Field(json_schema_extra={"identifier": True}))

        assert "Pydantic `Field(...)` default" in message

    def test_a_field_default_on_a_value_object_descriptor_raises(self):
        with pytest.raises(IncorrectUsageError, match="Pydantic `Field"):

            class Shipment(BaseValueObject):
                cost: ValueObject(Money) = Field(None, alias="cost")


class TestRefusedAnnotationWithAFieldDefault:
    def test_a_none_default_on_a_refused_annotation_names_the_type(self):
        message = _refusal(tuple[int, int], value=field(default=None))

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
