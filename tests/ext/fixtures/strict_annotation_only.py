"""Fixture: the annotation-only field form under mypy --strict.

``name: FieldSpec(str, ...)`` puts a call in the annotation, which mypy rejects at
parse time and keeps no Python type for. The plugin drops the annotation and
accepts each field as a keyword, so construction by keyword is clean. The
fields resolve to ``Any``.
"""

from protean import Aggregate, Command, Entity, Event, Projection, Query, ValueObject
from protean.domain import Domain
from protean.fields import FieldSpec, field

domain = Domain(name="Strict")


class Money(ValueObject, domain=domain):
    amount: FieldSpec(float, required=True)
    currency: FieldSpec(str, max_length=3)


class LineItem(Entity, part_of="Order", domain=domain):
    sku: FieldSpec(str, required=True)
    quantity: FieldSpec(int, default=1)


class Order(Aggregate, domain=domain):
    customer: FieldSpec(str, required=True, max_length=50)
    total: Money | None = None
    lines: list[LineItem] = field(default_factory=list)

    def describe(self) -> str:
        return f"{self.customer}: {len(self.lines)} lines"

    def rename(self, customer: str) -> None:
        self.customer = customer


class PlaceOrder(Command, part_of=Order, domain=domain):
    order_id: FieldSpec(str, required=True)


class OrderPlaced(Event, part_of=Order, domain=domain):
    order_id: FieldSpec(str, required=True)


class OrderSummary(Projection, domain=domain):
    order_id: FieldSpec(str, identifier=True)
    customer: FieldSpec(str, max_length=50)


class GetOrderSummary(Query, part_of=OrderSummary, domain=domain):
    order_id: FieldSpec(str, required=True)


# A private name is not a constructor keyword, and an annotation-only field
# with a value keeps it.
class Profile(Aggregate, domain=domain):
    _cache: FieldSpec(str, max_length=50)
    nickname: FieldSpec(str, max_length=20) = None


class Book(Aggregate, domain=domain):
    title: FieldSpec(str, required=True)


order = Order(
    customer="Ada",
    total=Money(amount=1.5, currency="USD"),
    lines=[LineItem(sku="A1", quantity=2)],
)
order.lines.append(LineItem(sku="B2"))
PlaceOrder(order_id="o1")
OrderPlaced(order_id="o1")
OrderSummary(order_id="o1", customer="Ada")
GetOrderSummary(order_id="o1")
Book(title="Dune")
Book()

reveal_type(order.customer)  # R: Any


# A call without keyword arguments is a field only when it names a Protean
# field factory.
def make_label() -> str:
    return "label"


class Misdeclared(Aggregate, domain=domain):
    label: make_label()  # E: valid-type


Profile(nickname="ada")
Profile(_cache="x")  # E: call-arg

# An unknown keyword is still an error.
Order(customr="Ada")  # E: call-arg
