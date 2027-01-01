"""Fixture: the uses of a shared-type field for which mypy keeps its own result."""

from typing import ClassVar, Final, Protocol

from protean import Aggregate
from protean.fields import field

type CustomerId = str
type OrderId = str
type Email = str
type Quantity = int


class Order(Aggregate):
    customer_id: CustomerId
    email: Email | None = None
    quantity: Quantity = 0
    status: str = field(choices=["draft", "sent"], default="draft")


# An assignment narrows an optional field.
def narrow(order: Order, text: str | None, order_id: OrderId) -> None:
    order.email = "a@b.c"
    reveal_type(order.email)  # R: Email
    order.email.upper()
    order.email = None
    reveal_type(order.email)  # R: None
    order.email = text
    reveal_type(order.email)  # R: Email | None
    order.email.upper()  # E: union-attr
    order.email = order_id  # P: assignment


def narrow_in_a_function() -> None:
    class Draft(Aggregate):
        email: Email | None = None

    draft = Draft()
    draft.email = "a@b.c"
    reveal_type(draft.email)  # R: Email


class Contact(Aggregate):
    reference: CustomerId | str


# The plain type in the union takes each shared type of text.
def refer(order_id: OrderId) -> None:
    Contact(reference=order_id)


# A variable with no annotation takes the shared type.
def count(order: Order) -> None:
    total = order.quantity
    total += 1  # P: assignment
    plain: int = order.quantity
    plain += 1


# A function that returns an element is no constructor.
def call_functions(order_id: OrderId) -> None:
    def make(customer_id: str) -> Order:
        return Order(customer_id=customer_id)

    make(order_id)
    Order(customer_id=order_id)  # P: arg-type


class WithConstructor(Aggregate):
    customer_id: CustomerId

    def __init__(self, customer_id: str) -> None: ...


def call_own_constructor(order_id: OrderId) -> None:
    WithConstructor(order_id)
    WithConstructor(3)  # E: arg-type


# mypy compares a field with the same field of a base class on the plain types.
class DefaultOnly(Order):
    customer_id = "c1"


class PlainType(Order):
    customer_id: str = "c1"


class WrongType(Order):
    customer_id: int  # E: assignment


class WrongDefault(Order):
    customer_id = 3  # E: assignment


class OtherShared(Order):
    customer_id: OrderId


class NoChoices(Order):
    status: str = "lost"


class WrongStatus(Order):
    status: int = 3  # E: assignment


class NotAField(Order):
    customer_id: ClassVar[str] = "c1"  # E: misc


class Constants(Aggregate):
    default_id: ClassVar[CustomerId] = "c1"  # P: assignment
    last_id: Final[CustomerId] = "c2"  # P: assignment


reveal_type(Constants.default_id)  # R: CustomerId


class OwnerShared(Aggregate, abstract=True):
    owner: CustomerId


class OwnerText(Aggregate, abstract=True):
    owner: str


class OwnerNumber(Aggregate, abstract=True):
    owner: int


class SharedAndText(OwnerShared, OwnerText): ...


class TextAndShared(OwnerText, OwnerShared): ...


class SharedAndNumber(OwnerShared, OwnerNumber): ...  # E: misc


class SecondBaseDiffers(OwnerShared, OwnerNumber):
    owner: str  # E: assignment


# A protocol takes the plain type of a field, or the same shared type.
class HasText(Protocol):
    customer_id: str


class HasShared(Protocol):
    customer_id: CustomerId


class HasOtherShared(Protocol):
    customer_id: OrderId


class HasNumber(Protocol):
    customer_id: int


class HasProperty(Protocol):
    @property
    def customer_id(self) -> str: ...


class HasOptional(Protocol):
    email: str | None


class HasStatus(Protocol):
    status: str


def match_protocols(order: Order) -> None:
    text: HasText = order
    shared: HasShared = order
    other: HasOtherShared = order  # P: assignment
    number: HasNumber = order  # E: assignment
    read_only: HasProperty = order
    optional: HasOptional = order
    status: HasStatus = order
    print(text, shared, other, number, read_only, optional, status)
