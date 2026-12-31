"""The forms of ``@computed`` that raise, and where each kind of element refuses it."""

from decimal import Decimal
from functools import cached_property, wraps
from typing import Annotated

import pytest
from pydantic import BaseModel, computed_field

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
from protean.core.index import Index
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    InvalidOperationError,
)
from protean.fields import String, computed, field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import attributes, fields


class Order(Aggregate):
    number: str


class OrderItem(Entity, part_of=Order):
    price: Decimal


class Money(ValueObject):
    amount: Decimal

    @computed
    def with_tax(self) -> Decimal:
        return self.amount * 2


class Address(ValueObject):
    price: Money


class PlainMoney(ValueObject):
    amount: Decimal

    @property
    def with_tax(self) -> Decimal:
        return self.amount * 2


def _refusal(build) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        build()
    return str(exc.value)


class TestTheMethod:
    def test_no_return_annotation(self):
        def build():
            class Cart(Aggregate):
                @computed
                def total(self):
                    return 1

        message = _refusal(build)
        assert "`Cart.total`" in message
        assert "no return annotation" in message
        assert "def total(self) -> int:" in message

    def test_a_none_return_annotation(self):
        def build():
            class Cart(Aggregate):
                @computed
                def total(self) -> None:
                    return None

        assert "`Cart.total` is a `@computed` method that returns `None`" in _refusal(
            build
        )

    @pytest.mark.parametrize(
        ("inner", "shown"),
        [(property, "`@property`"), (cached_property, "`@cached_property`")],
    )
    def test_stacked_outside_a_property(self, inner, shown):
        def build():
            class Cart(Aggregate):
                @computed
                @inner
                def total(self) -> int:
                    return 1

        message = _refusal(build)
        assert "`Cart.total`" in message
        assert shown in message

    @pytest.mark.parametrize(
        "outer", [property, cached_property, classmethod, staticmethod]
    )
    def test_stacked_inside_another_decorator(self, outer):
        def build():
            class Cart(Aggregate):
                @outer
                @computed
                def total(self) -> int:
                    return 1

        assert f"`Cart.total` stacks `@computed` with `@{outer.__name__}`" in _refusal(
            build
        )

    def test_stacked_on_a_static_method(self):
        def build():
            class Cart(Aggregate):
                @computed
                @staticmethod
                def total() -> int:
                    return 1

        assert "`Cart.total` stacks `@computed` with a `staticmethod`" in _refusal(
            build
        )

    def test_a_second_parameter(self):
        def build():
            class Cart(Aggregate):
                @computed
                def total(self, rate: int = 1, *extra, currency="INR") -> int:
                    return rate

        message = _refusal(build)
        assert "`Cart.total`" in message
        assert "takes `rate`, `currency`, `extra`" in message

    def test_no_self(self):
        def build():
            class Cart(Aggregate):
                @computed
                def total() -> int:
                    return 1

        assert "Write it as `def total(self)`" in _refusal(build)

    @pytest.mark.parametrize("kind", ["keyword_only", "keywords"])
    def test_no_positional_self(self, kind):
        def keyword_only(*, me) -> int:
            return 1

        def keywords(**values) -> int:
            return 1

        method = {"keyword_only": keyword_only, "keywords": keywords}[kind]

        def build():
            class Cart(Aggregate):
                total = computed(method)

        assert "Write it as `def total(self)`" in _refusal(build)

    def test_a_coroutine_or_generator_function(self):
        async def coroutine(self) -> int:
            return 1

        def generator(self) -> int:
            yield 1

        async def async_generator(self) -> int:
            yield 1

        for method in (coroutine, generator, async_generator):

            def build(method=method):
                class Cart(Aggregate):
                    total = computed(method)

            message = _refusal(build)
            assert "`Cart.total`" in message
            assert "`async def` or `yield`" in message

    def test_a_wrapper_with_a_second_parameter(self):
        def one_parameter(self) -> int:
            return 1

        @wraps(one_parameter)
        def wrapper(self, rate):
            return rate

        def build():
            class Cart(Aggregate):
                total = computed(wrapper)

        assert "takes `rate`" in _refusal(build)

    def test_a_wrapper_that_passes_its_arguments_on(self):
        def two_parameters(self, rate) -> int:
            return rate

        @wraps(two_parameters)
        def wrapper(*args, **kwargs):
            return two_parameters(*args, **kwargs)

        def build():
            class Cart(Aggregate):
                total = computed(wrapper)

        assert "takes `rate`" in _refusal(build)

    def test_a_legal_wrapper(self):
        def two_parameters(self, rate) -> int:
            return self.price * rate

        @wraps(two_parameters)
        def fills_the_rate(self):
            return two_parameters(self, 3)

        def one_parameter(self) -> int:
            return self.price

        @wraps(one_parameter)
        def passes_on(*args, **kwargs):
            return one_parameter(*args, **kwargs)

        class Cart(ValueObject):
            price: int
            total = computed(fills_the_rate)
            same = computed(passes_on)

        assert Cart(price=2).to_dict() == {"price": 2, "total": 6, "same": 2}

    @pytest.mark.parametrize("base", [Aggregate, Entity, Projection])
    def test_a_method_named_id(self, base):
        options = {"part_of": Order} if base is Entity else {}

        class Identified:
            @computed
            def id(self) -> str:
                return "1"

        def in_the_body():
            class Cart(base, **options):
                @computed
                def id(self) -> str:
                    return "1"

        def in_a_mixin():
            class Cart(Identified, base, **options):
                pass

        for build in (in_the_body, in_a_mixin):
            assert "`Cart` has a `@computed` method named `id`" in _refusal(build)

    def test_a_method_named_id_on_a_decorated_class(self, test_domain):
        def build():
            @test_domain.aggregate
            class Cart:
                @computed
                def id(self) -> str:
                    return "1"

        assert "`Cart` has a `@computed` method named `id`" in _refusal(build)

    def test_a_method_named_id_is_legal_on_a_value_object(self):
        class Tag(ValueObject):
            text: str

            @computed
            def id(self) -> str:
                return self.text

        assert Tag(text="a").to_dict() == {"text": "a", "id": "a"}

    def test_an_underscore_alone_gets_no_suggested_name(self):
        def build():
            class Cart(Aggregate):
                @computed
                def _(self) -> int:
                    return 1

        assert "Rename it, because a field name starts" in _refusal(build)

    def test_a_name_that_starts_with_an_underscore(self):
        def build():
            class Cart(Aggregate):
                @computed
                def _total(self) -> int:
                    return 1

        assert "Rename it to `total`" in _refusal(build)

    def test_a_name_that_a_base_declares_as_a_field(self):
        class Base(Aggregate, abstract=True):
            total: int = 0

        def build():
            class Cart(Base):
                @computed
                def total(self) -> int:
                    return 1

        assert "`Cart` declares `total` both as a field" in _refusal(build)

    def test_a_name_that_a_base_declares_as_a_value_object_field(self):
        class Base(Aggregate, abstract=True):
            total: Money | None = None

        def build():
            class Cart(Base):
                @computed
                def total(self) -> int:
                    return 1

        assert "`Cart` declares `total` both as a field" in _refusal(build)

    def test_a_name_that_the_class_annotates(self):
        def build():
            class Cart(Aggregate):
                total: int

                @computed
                def total(self) -> int:
                    return 1

        assert "`Cart` declares `total` both as a field" in _refusal(build)

    @pytest.mark.parametrize("declared", [String(), field(default=1)])
    def test_a_name_that_a_plain_mixin_assigns_a_field_to(self, declared):
        class Totalled:
            total = declared

        def build():
            class Cart(Totalled, Aggregate):
                @computed
                def total(self) -> int:
                    return 1

        assert "`Cart` declares `total` both as a field" in _refusal(build)

    def test_an_assignment_on_a_plain_class(self):
        class Totalled:
            @computed
            def total(self) -> int:
                return 1

        with pytest.raises(InvalidOperationError, match="`Totalled.total`"):
            Totalled().total = 5

    def test_a_plain_mixin_gets_the_same_check(self):
        class Totalled:
            @computed
            def total(self):
                return 1

        def build():
            class Cart(Totalled, Aggregate):
                pass

        assert "`Totalled.total`" in _refusal(build)


class Point:
    def __init__(self, x: int) -> None:
        self.x = x


def _read_point(value) -> Point:
    return value if isinstance(value, Point) else Point(int(value))


def _write_point(point: Point) -> str:
    return str(point.x)


type StoredPoint = Annotated[
    Point, field(converter=_read_point, serializer=_write_point)
]
type Label = Annotated[str, field(max_length=20)]


class TestTheReturnType:
    def test_the_advice_for_a_plain_class_can_be_followed(self):
        def build():
            class Pin(ValueObject):
                @computed
                def at(self) -> Point:
                    return Point(1)

        message = _refusal(build)
        assert "annotate the method with a shared type" in message
        assert "declare the field with" not in message

        class Pin(ValueObject):
            x: int

            @computed
            def at(self) -> StoredPoint:
                return Point(self.x)

        assert Pin(x=3).to_dict() == {"x": 3, "at": "3"}

    def test_the_advice_for_an_index_key_can_be_followed(self, test_domain):
        class Unbounded(Aggregate, indexes=[Index("label")]):
            @computed
            def label(self) -> str:
                return "a"

        class Bounded(Aggregate, indexes=[Index("label")]):
            @computed
            def label(self) -> Label:
                return "a"

        test_domain.register(Bounded)
        test_domain.init(traverse=False)
        assert attributes(Bounded)["label"].max_length == 20

        def initialize():
            test_domain.register(Unbounded)
            test_domain.init(traverse=False)

        message = _refusal(initialize)
        assert "Annotate the `@computed` method `label` with a shared type" in message

    def test_an_illegal_type_raises_the_error_of_a_field(self):
        def declare_field():
            class Cart(Aggregate):
                total: tuple[int, int]

        def declare_computed():
            class Cart(Aggregate):
                @computed
                def total(self) -> tuple[int, int]:
                    return (1, 2)

        assert _refusal(declare_computed) == _refusal(declare_field)

    @pytest.mark.parametrize(
        "annotation",
        [OrderItem, OrderItem | None, list[OrderItem], Order],
        ids=["entity", "optional", "list", "aggregate"],
    )
    def test_an_entity(self, annotation):
        def build():
            class Cart(Aggregate):
                @computed
                def first(self) -> annotation:
                    return None

        message = _refusal(build)
        assert "`Cart.first`" in message
        assert "value object" in message

    def test_a_string_that_names_an_entity_raises_at_init(self, test_domain):
        class Cart(Aggregate):
            @computed
            def first(self) -> "CartLine | None":
                return None

        class CartLine(Entity, part_of=Cart):
            price: int

        test_domain.register(Cart)
        test_domain.register(CartLine)

        message = _refusal(lambda: test_domain.init(traverse=False))
        assert "`Cart.first`" in message
        assert "`CartLine`" in message
        assert "value object" in message

    @pytest.mark.parametrize("base", [Aggregate, ValueObject])
    def test_an_undefined_name_raises_at_init(self, test_domain, base):
        class Cart(base):
            code: str

            @computed
            def place(self) -> "list[Nowhere]":  # noqa: F821 - undefined on purpose
                return []

        test_domain.register(Cart)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "`Cart` names an undefined type" in str(exc.value)
        assert "`place` names `Nowhere`" in str(exc.value)

    def test_a_return_annotation_that_does_not_parse_raises_at_init(self, test_domain):
        class Cart(Aggregate):
            @computed
            def lines(self) -> "list[":
                return []

        test_domain.register(Cart)

        message = _refusal(lambda: test_domain.init(traverse=False))
        assert "`Cart.lines`" in message
        assert "`list[`" in message
        assert "not a valid Python expression" in message

    def test_a_name_that_two_value_objects_share_raises_at_init(self, test_domain):
        def tag(size: int) -> type[ValueObject]:
            class SharedTag(ValueObject):
                text: str = field(max_length=size)

            SharedTag.__module__ = f"shop{size}"
            return SharedTag

        class Cart(Aggregate):
            @computed
            def tag(self) -> "SharedTag | None":  # noqa: F821 - known at init
                return None

        for element in (Cart, tag(1), tag(2)):
            test_domain.register(element)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "more than one value object" in str(exc.value)


class TestEvents:
    def test_a_computed_method(self):
        def build():
            class OrderPlaced(Event, part_of=Order):
                price: int

                @computed
                def total(self) -> int:
                    return self.price

        message = _refusal(build)
        assert "`OrderPlaced`" in message
        assert "`total`" in message
        assert "`@property`" in message

    def test_a_property_above_a_computed_method(self):
        def build():
            class OrderPlaced(Event, part_of=Order):
                @property
                @computed
                def total(self) -> int:
                    return 1

        message = _refusal(build)
        assert "The event `OrderPlaced` declares `total` with `@computed`" in message
        assert "`@property`" in message

    def test_a_property_is_legal(self, test_domain):
        class OrderPlaced(Event, part_of=Order):
            price: int

            @property
            def total(self) -> int:
                return self.price * 2

        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)

        event = OrderPlaced(price=2)
        assert event.total == 4
        assert "total" not in event.to_dict()

    @pytest.mark.parametrize(
        "annotation",
        [Money, Money | None, list[Money], set[Money], dict[str, Money]],
        ids=["alone", "optional", "list", "set", "dict"],
    )
    def test_a_value_object_with_a_computed_method(self, annotation):
        def build():
            class PriceChanged(Event, part_of=Order):
                price: annotation

        message = _refusal(build)
        for name in ("`PriceChanged`", "`price`", "`Money`", "`with_tax`"):
            assert name in message
        assert "`@property`" in message

    def test_a_value_object_field_function(self):
        def build():
            class PriceChanged(Event, part_of=Order):
                price: Money | None = None

        assert "`price`" in _refusal(build)

    @pytest.mark.parametrize(
        "nested",
        [Money | None, list[Money], set[Money], dict[str, Money]],
        ids=["optional", "list", "set", "dict"],
    )
    def test_a_nested_value_object_in_each_shape(self, nested):
        class Quote(ValueObject):
            price: nested

        def build():
            class Quoted(Event, part_of=Order):
                quote: Quote

        message = _refusal(build)
        for name in ("`Quoted`", "`quote`", "`Money`", "`with_tax`"):
            assert name in message

    def test_a_nested_value_object(self):
        def build():
            class Shipped(Event, part_of=Order):
                address: Address

        message = _refusal(build)
        for name in ("`Shipped`", "`address`", "`Money`", "`with_tax`"):
            assert name in message

    def test_a_value_object_with_a_property_is_legal(self, test_domain):
        class PriceChanged(Event, part_of=Order):
            price: PlainMoney

        for element in (Order, PriceChanged):
            test_domain.register(element)
        test_domain.init(traverse=False)

        event = PriceChanged(price=PlainMoney(amount=Decimal(2)))
        assert event.price.with_tax == Decimal(4)

    def test_a_projected_entity_is_legal(self):
        class PricedItem(Entity, part_of=Order):
            price: Money

        item_cls = _value_object_from_entity(PricedItem)

        class ItemAdded(Event, part_of=Order):
            item: item_cls

        assert "item" in ItemAdded.model_fields

    def test_a_late_name_raises_at_init(self, test_domain):
        from tests.field import computed_late_names as late

        for element in (late.Product, late.PriceChanged, late.Money):
            test_domain.register(element)

        message = _refusal(lambda: test_domain.init(traverse=False))
        for name in ("`PriceChanged`", "`price`", "`Money`", "`with_tax`"):
            assert name in message
        assert "`@property`" in message

    def test_a_late_name_in_a_nested_value_object_raises_at_init(self, test_domain):
        from tests.field import computed_late_names as late

        for element in (late.Product, late.Shipped, late.Address, late.Money):
            test_domain.register(element)

        message = _refusal(lambda: test_domain.init(traverse=False))
        for name in ("`Shipped`", "`address`", "`Money`", "`with_tax`"):
            assert name in message

    def test_an_entity_projected_before_its_value_object_exists(self, test_domain):
        from tests.field import computed_late_names as late

        for element in (
            late.Product,
            late.Line,
            late.LineAdded,
            late.Parcel,
            late.ParcelSent,
            late.Address,
            late.Money,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

        event = late.LineAdded(
            line=late.LineValue.from_dict(
                {
                    "price": {"amount": 2, "with_tax": 4},
                    "address": {"price": {"amount": 3, "with_tax": 6}},
                }
            )
        )
        assert event.line.price.with_tax == Decimal(4)
        assert event.line.address.price.with_tax == Decimal(6)
        assert not isinstance(event.line.price, late.Money)

        sent = late.ParcelSent(
            parcel=late.ParcelValue.from_dict(
                {"address": {"price": {"amount": 3, "with_tax": 7}}}
            )
        )
        assert sent.parcel.address.price.with_tax == Decimal(7)
        held_cls = embedded_value_object_cls(fields(late.ParcelValue)["address"])
        assert held_cls is type(sent.parcel.address)
        assert held_cls is not late.Address


ELEMENT_KINDS = {
    "aggregate": (Aggregate, {}, "`@computed` from `protean.fields`"),
    "entity": (Entity, {"part_of": Order}, "`@computed` from `protean.fields`"),
    "value_object": (ValueObject, {}, "`@computed` from `protean.fields`"),
    "projection": (Projection, {}, "`@computed` from `protean.fields`"),
    "command": (Command, {"part_of": Order}, "`@computed` from `protean.fields`"),
    "event": (Event, {"part_of": Order}, "Protean's `@computed`"),
    "query": (Query, {}, "`@computed` from `protean.fields`"),
    "process_manager": (ProcessManager, {}, "`@computed` from `protean.fields`"),
}
kinds = pytest.mark.parametrize("kind", list(ELEMENT_KINDS))


class TestPydanticComputedField:
    @kinds
    def test_a_class_statement(self, kind):
        base, options, fix = ELEMENT_KINDS[kind]

        def build():
            class Priced(base, **options):
                @computed_field
                @property
                def total(self) -> int:
                    return 1

        message = _refusal(build)
        assert "`Priced` has a Pydantic `@computed_field`: `total`" in message
        assert fix in message

    @kinds
    def test_a_plain_mixin(self, kind):
        base, options, fix = ELEMENT_KINDS[kind]

        class Totalled:
            @computed_field
            def total(self):
                return 1

        def build():
            class Priced(Totalled, base, **options):
                pass

        message = _refusal(build)
        assert "`total`" in message
        assert fix in message

    def test_a_decorated_class_and_its_plain_base(self, test_domain):
        class Totalled:
            @computed_field
            @property
            def total(self) -> int:
                return 1

        class Direct:
            @computed_field
            @property
            def total(self) -> int:
                return 1

        class Inherits(Totalled):
            price: int

        for cls in (Direct, Inherits):
            message = _refusal(lambda cls=cls: test_domain.aggregate(cls))
            assert f"`{cls.__name__}` has a Pydantic `@computed_field`" in message

    def test_a_replaced_mixin_method_is_legal(self, test_domain):
        class Totalled:
            @computed_field
            @property
            def total(self) -> int:
                return 1

        class Priced(Totalled, Aggregate):
            @computed
            def total(self) -> int:
                return 2

        class Discounted(Priced):
            pass

        for cls in (Priced, Discounted):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        assert Priced().total == 2
        assert Discounted().total == 2

    @pytest.mark.parametrize("mixin_base", [object, BaseModel])
    def test_a_replaced_mixin_method_leaves_no_pydantic_computed_field(
        self, test_domain, mixin_base
    ):
        class Totalled(mixin_base):
            @computed_field
            @property
            def total(self) -> int:
                return 1

        class Priced(Totalled, Aggregate):
            @property
            def total(self):
                return 2

        class Discounted(Priced):
            pass

        for cls in (Priced, Discounted):
            test_domain.register(cls)
        test_domain.init(traverse=False)

        for cls in (Priced, Discounted):
            assert cls().total == 2
            assert cls.model_computed_fields == {}

        class Plain(Totalled, BaseModel):
            pass

        assert Plain().model_dump() == {"total": 1}

    @pytest.mark.parametrize(
        ("mixin_base", "replacement"), [(object, computed), (BaseModel, property)]
    )
    def test_a_method_replaced_on_one_side_of_a_diamond_is_legal(
        self, test_domain, mixin_base, replacement
    ):
        class Totalled(mixin_base):
            @computed_field
            @property
            def total(self) -> int:
                return 1

        class Left(Totalled):
            pass

        class Right(Totalled):
            @replacement
            def total(self) -> int:
                return 2

        class Priced(Left, Right, Aggregate):
            pass

        test_domain.register(Priced)
        test_domain.init(traverse=False)

        assert Priced().total == 2

        def build():
            class Refused(Left, Aggregate):
                pass

        assert "`Refused` has a Pydantic `@computed_field`: `total`" in _refusal(build)
