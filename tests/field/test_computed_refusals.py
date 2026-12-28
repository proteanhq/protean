"""The forms of ``@computed`` that raise, and where each kind of element refuses it."""

from decimal import Decimal
from functools import cached_property

import pytest
from pydantic import computed_field

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    value_object_from_entity,
)
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import computed, field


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

    def test_a_plain_mixin_gets_the_same_check(self):
        class Totalled:
            @computed
            def total(self):
                return 1

        def build():
            class Cart(Totalled, Aggregate):
                pass

        assert "`Totalled.total`" in _refusal(build)


class TestTheReturnType:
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
                price = ValueObjectField(Money)

        assert "`price`" in _refusal(build)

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

        item_cls = value_object_from_entity(PricedItem)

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

        test_domain.register(Priced)
        test_domain.init(traverse=False)

        assert Priced().total == 2
