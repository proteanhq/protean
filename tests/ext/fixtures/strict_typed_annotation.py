"""Fixture: the typed-annotation field form under mypy --strict.

Every element kind that is constructed by keyword declares each field as
``name: <type>``. Construction by keyword type-checks and each field keeps its
concrete type. Lines marked ``# R:`` carry the expected
revealed type, and lines marked ``# E:`` the expected error code.
"""

from protean import Aggregate, Command, Entity, Event, Projection, Query, ValueObject
from protean.domain import Domain
from protean.fields import auto, field

domain = Domain(name="Strict")


class Money(ValueObject, domain=domain):
    amount: float
    currency: str | None = field(max_length=3, default=None)


class LineItem(Entity, part_of="Order", domain=domain):
    sku: str
    quantity: int = 1


class Shipment(Entity, part_of="Order", domain=domain):
    carrier: str | None = None


class Order(Aggregate, domain=domain):
    customer: str = field(max_length=50)
    note: str | None = None
    tags: list[str] = field(default_factory=list)
    total: Money
    discount: Money | None = None
    lines: list[LineItem] = field(default_factory=list)
    shipment: Shipment | None = None


class PlaceOrder(Command, part_of=Order, domain=domain):
    order_id: str
    customer: str


class OrderPlaced(Event, part_of=Order, domain=domain):
    order_id: str
    total: float | None = None


class OrderSummary(Projection, domain=domain):
    order_id: str = auto(identifier=True)
    customer: str | None = None


class GetOrderSummary(Query, part_of=OrderSummary, domain=domain):
    order_id: str


money = Money(amount=1.5, currency="USD")
line = LineItem(sku="A1", quantity=2)
order = Order(
    customer="Ada",
    total=money,
    discount=None,
    lines=[line],
    shipment=Shipment(carrier="UPS"),
)
command = PlaceOrder(order_id="o1", customer="Ada")
event = OrderPlaced(order_id="o1", total=1.5)
summary = OrderSummary(order_id="o1", customer="Ada")
query = GetOrderSummary(order_id="o1")

reveal_type(money.amount)  # R: float
reveal_type(money.currency)  # R: str | None
reveal_type(line.sku)  # R: str
reveal_type(line.quantity)  # R: int
reveal_type(order.customer)  # R: str
reveal_type(order.note)  # R: str | None
reveal_type(order.tags)  # R: list[str]
reveal_type(order.total)  # R: Money
reveal_type(order.total.amount)  # R: float
reveal_type(order.discount)  # R: Money | None
reveal_type(order.lines)  # R: list[LineItem]
reveal_type(order.shipment)  # R: Shipment | None
reveal_type(command.customer)  # R: str
reveal_type(event.total)  # R: float | None
reveal_type(summary.customer)  # R: str | None
reveal_type(query.order_id)  # R: str


# An aggregate may declare its own identity type.
class Counter(Aggregate, domain=domain):
    id: int = field(identifier=True)


reveal_type(Counter(id=1).id)  # R: int


class Wallet(Aggregate, domain=domain):
    balance: Money | None = field(default_factory=lambda: Money(amount=0))


reveal_type(Wallet().balance)  # R: Money | None


# An unknown keyword is still an error on every kind.
Order(customr="Ada")  # E: call-arg
GetOrderSummary(order="o1")  # E: call-arg
