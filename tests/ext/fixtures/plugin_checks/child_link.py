"""Fixture: a child entity has its parent's identifier and its parent as attributes."""

from typing import Final

from protean import Aggregate, Entity
from protean.fields import auto, field

type OrderId = str
type CustomerId = str


# The parent stands before its child.
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity):
    sku: str
    customer_id: CustomerId | None = None

    def show(self) -> None:
        reveal_type(self.order_id)  # R: OrderId  # N: attr-defined
        reveal_type(self.order)  # R: Order  # N: attr-defined


# The child stands before its parent.
class Page(Entity):
    number: int

    def show(self) -> None:
        reveal_type(self.book_isbn)  # R: str  # N: attr-defined


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)
    pages: list[Page] = field(default_factory=list, via="book_isbn")


# One child, and a parent with the added ``id``.
class Address(Entity):
    street: str


class Customer(Aggregate):
    address: Address | None = None


# An entity can hold a child too, and a subclass of a parent is a parent.
class Shelf(Entity):
    labels: list[str | int] = field(default_factory=list)
    boxes: list["Crate"] = field(default_factory=list)


class Crate(Entity):
    weight: int = 0


class Base(Aggregate, abstract=True):
    notes: list["Note"] = field(default_factory=list)


class Report(Base):
    title: str = ""


class Note(Entity):
    text: str = ""


# mypy knows the value of a ``Final`` name.
LOT_LINK: Final = "sale_ref"
BID_LINK = "sale_number"


class Lot(Entity):
    title: str = ""


class Bid(Entity):
    amount: int = 0


class Sale(Aggregate):
    lots: list[Lot] = field(default_factory=list, via=LOT_LINK)
    bids: list[Bid] = field(default_factory=list, via=BID_LINK)


def use_via(lot: Lot, bid: Bid) -> None:
    reveal_type(lot.sale_ref)  # R: str  # N: attr-defined
    lot.sale_id  # E: attr-defined
    bid.sale_id  # E: attr-defined
    reveal_type(bid.sale)  # R: Sale  # N: attr-defined


# Two fields that hold one child class give it both links.
class Worker(Entity):
    name: str = ""


class Firm(Aggregate):
    employees: list[Worker] = field(default_factory=list, via="employer_id")
    contractors: list[Worker] = field(default_factory=list, via="client_id")


def use_two_links(worker: Worker) -> None:
    reveal_type(worker.employer_id)  # R: str  # N: attr-defined
    reveal_type(worker.client_id)  # R: str  # N: attr-defined
    reveal_type(worker.firm)  # R: Firm  # N: attr-defined
    worker.firm_id  # E: attr-defined


# A field that a subclass declares again replaces the inherited one.
class Part(Entity):
    size: int = 0


class Tag(Entity):
    text: str = ""


class Machine(Aggregate, abstract=True):
    parts: list[Part] = field(default_factory=list, via="old_ref")
    tags: list[Tag] = field(default_factory=list)


class Engine(Machine):
    parts: list[Part] = field(default_factory=list, via="new_ref")
    tags: list[str] = field(default_factory=list)  # type: ignore[assignment]


def use_replaced(part: Part, tag: Tag) -> None:
    reveal_type(part.new_ref)  # R: str  # N: attr-defined
    part.old_ref  # E: attr-defined
    tag.engine  # E: attr-defined
    tag.engine_id  # E: attr-defined


# An aggregate is no child, so it gets no link.
class Invoice(Aggregate):
    report: Report | None = None


def use_aggregate(report: Report) -> None:
    report.invoice  # E: attr-defined
    report.invoice_id  # E: attr-defined


# A name that the child declares keeps its own type.
class Team(Aggregate):
    members: list["Member"] = field(default_factory=list)


class Member(Entity):
    team_id: int = 0


def use(
    item: OrderItem, address: Address, crate: Crate, note: Note, member: Member
) -> None:
    item.order = "o1"  # P: assignment
    OrderItem(sku="s", customer_id=item.order_id)  # P: arg-type  # N: attr-defined
    reveal_type(address.customer_id)  # R: str  # N: attr-defined
    reveal_type(address.customer)  # R: Customer  # N: attr-defined
    reveal_type(crate.shelf_id)  # R: str  # N: attr-defined
    reveal_type(note.report)  # R: Report  # N: attr-defined
    note.base  # E: attr-defined
    reveal_type(member.team_id)  # R: int


OrderItem(sku="s", order_id="o1")  # E: call-arg
OrderItem(sku="s", order=Order())  # E: call-arg
Page(number=1, book_isbn="1")  # E: call-arg
