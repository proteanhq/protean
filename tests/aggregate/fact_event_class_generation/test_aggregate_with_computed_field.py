"""A fact event stores each ``@computed`` value as a plain field."""

from decimal import Decimal

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import computed, field
from protean.utils.reflection import fields


class Money(ValueObject):
    amount: Decimal

    @computed
    def with_tax(self) -> Decimal:
        return self.amount * 2


class Address(ValueObject):
    city: str
    fee: Money


class OrderItem(Entity, part_of="Order"):
    price: Money
    quantity: int

    @computed
    def subtotal(self) -> Decimal:
        return self.price.with_tax * self.quantity


class Order(Aggregate, fact_events=True):
    items: list[OrderItem] = field(default_factory=list)
    price: Money
    refund = ValueObjectField(Money)
    address: Address | None = None
    history: list[Money] = field(default_factory=list)

    @computed
    def total(self) -> Decimal:
        return sum((item.subtotal for item in self.items), Decimal(0))

    @computed
    def summary(self) -> Money | None:
        return Money(amount=self.total) if self.items else None


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Money, Address, Order, OrderItem):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def order() -> Order:
    money = Money(amount=Decimal(5))
    return Order(
        items=[OrderItem(price=Money(amount=Decimal(3)), quantity=2)],
        price=money,
        refund=money,
        address=Address(city="Pune", fee=money),
        history=[money],
    )


@pytest.fixture
def event(test_domain, order):
    test_domain.repository_for(Order).add(order)
    [message] = test_domain.event_store.read(f"test::order-fact-{order.id}")
    return message.to_domain_object()


def _value_object_of(cls: type, name: str) -> type:
    declared = fields(cls)[name]
    held = getattr(declared, "value_object_cls", None) or declared._python_type
    args = getattr(held, "__args__", (held,))
    [found] = [arg for arg in args if arg is not type(None)]
    return found


def test_the_class_declares_plain_fields():
    event_cls = Order._fact_event_cls

    assert event_cls.model_fields["total"].annotation is Decimal
    assert not any(declared.computed for declared in fields(event_cls).values())


@pytest.mark.parametrize("name", ["price", "refund", "summary", "history"])
def test_a_value_object_becomes_a_class_with_plain_fields(name):
    money_cls = _value_object_of(Order._fact_event_cls, name)

    assert money_cls is not Money
    assert money_cls.model_fields["with_tax"].annotation is Decimal
    assert fields(money_cls)["with_tax"].computed is False


def test_a_nested_value_object_becomes_a_class_with_plain_fields():
    address_cls = _value_object_of(Order._fact_event_cls, "address")
    money_cls = _value_object_of(address_cls, "fee")

    assert money_cls.model_fields["with_tax"].annotation is Decimal


def test_the_event_holds_the_values_at_the_save(event):
    assert event.total == Decimal(12)
    assert event.items[0].subtotal == Decimal(12)
    assert event.items[0].price.with_tax == Decimal(6)
    assert event.price.with_tax == Decimal(10)
    assert event.refund.with_tax == Decimal(10)
    assert event.address.fee.with_tax == Decimal(10)
    assert event.history[0].with_tax == Decimal(10)
    assert event.summary.with_tax == Decimal(24)


def test_a_later_formula_leaves_the_event_unchanged(test_domain, order, monkeypatch):
    test_domain.repository_for(Order).add(order)
    monkeypatch.setattr(Order.total, "method", lambda self: Decimal(0))
    monkeypatch.setattr(Money.with_tax, "method", lambda self: Decimal(0))

    [message] = test_domain.event_store.read(f"test::order-fact-{order.id}")
    event = message.to_domain_object()

    assert event.total == Decimal(12)
    assert event.price.with_tax == Decimal(10)
