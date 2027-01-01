"""Fixture: a value of one shared type passed or assigned where another is expected."""

from typing import Annotated

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.fields import auto, field

type CustomerId = str
type OrderId = str
type Email = Annotated[str, field(max_length=254)]
type Phone = Annotated[str, field(max_length=20)]
type Weight = int
type Tree = dict[str, Tree]


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str = field(max_length=50)
    email: Email | None = None
    phone: Phone = field(default="555")


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: CustomerId = field()


class Line(Entity):
    customer_id: CustomerId


class PlaceOrder(Command):
    customer_id: CustomerId


class OrderPlaced(Event):
    customer_id: CustomerId


class Reference(ValueObject):
    customer_id: CustomerId


class OrderCard(Projection):
    order_id: OrderId = field(identifier=True)
    customer_id: CustomerId


class Defaults(Aggregate):
    plain: CustomerId = "x"
    call: CustomerId = field(default="c")
    factory: CustomerId = field(default_factory=str)
    wrong_plain: CustomerId = 3  # E: assignment
    wrong_call: CustomerId = field(default=3)  # E: assignment


def read(customer: Customer, order: Order) -> None:
    reveal_type(Customer(name="a").customer_id)  # R: CustomerId
    reveal_type(customer.email)  # R: Email | None
    reveal_type(customer.phone)  # R: Phone
    text: str = order.order_id
    text.upper()
    order.order_id.upper()


def read_id(customer: Customer) -> None:
    customer.id  # E: attr-defined


def call(customer: Customer, order: Order, data: dict[str, str]) -> None:
    Order(customer_id="c1")
    Order(customer_id=customer.customer_id)
    Order(customer_id=order.order_id)  # P: arg-type
    Order(customer_id=3)  # E: arg-type
    Line(customer_id=order.order_id)  # P: arg-type
    PlaceOrder(customer_id=order.order_id)  # P: arg-type
    OrderPlaced(customer_id=order.order_id)  # P: arg-type
    Reference(customer_id=order.order_id)  # P: arg-type
    OrderCard(order_id="o", customer_id=order.order_id)  # P: arg-type
    Customer(name="a", email=customer.phone)  # P: arg-type
    Customer(name="a", email=customer.email)
    Customer(name="a", email="a@b.c")
    Customer(name="a", email=None)
    Order(**data)


def assign(customer: Customer, order: Order) -> None:
    order.customer_id = "c1"
    order.customer_id = customer.customer_id
    order.customer_id = order.order_id  # P: assignment
    order.customer_id = 3  # E: assignment
    customer.email = None
    customer.email = "a@b.c"
    customer.email = customer.phone  # P: assignment


# mypy reads these annotations through the same shared type, so a plain value is
# reported too.
def local_variable() -> None:
    x: OrderId = "o1"  # P: assignment
    print(x)


def returned() -> OrderId:
    return "o1"  # P: return-value


def parameter(order_id: OrderId) -> None: ...


parameter("o1")  # P: arg-type


def inside_a_function() -> None:
    class Parcel(Aggregate):
        parcel_id: OrderId = auto(identifier=True)
        customer_id: CustomerId

    def use(parcel: Parcel) -> None:
        Parcel(customer_id="c1")
        Parcel(customer_id=parcel.parcel_id)  # P: arg-type


# A shared type with another base type is another type for mypy itself.
class Box(Aggregate):
    weight: Weight = 0


def weigh(box: Box, order: Order) -> None:
    box.weight += 1
    reveal_type(box.weight)  # R: Weight
    Box(weight=order.order_id)  # E: arg-type


# A shared type inside a list reads as its base type.
class Mailing(Aggregate):
    customer_ids: list[CustomerId] = field(default_factory=list)
    tree: Tree | None = None


def mail(mailing: Mailing, names: list[str]) -> None:
    reveal_type(mailing.customer_ids)  # R: list[str]
    mailing.customer_ids = names


# A subclass can give a field another shared type with the same base type.
class Draft(Aggregate):
    owner_id: CustomerId


class SentDraft(Draft):
    owner_id: OrderId


def send(draft: SentDraft, customer: Customer) -> None:
    reveal_type(draft.owner_id)  # R: OrderId
    SentDraft(owner_id=customer.customer_id)  # P: arg-type
