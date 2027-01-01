"""An Order slice whose aggregate holds a ``choices`` field, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event
from protean.fields import field

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    name: str = field(max_length=100)


class Order(Aggregate, domain=domain):
    name: str = field(max_length=100)
    status: str | None = field(max_length=20, choices=["OPEN", "CLOSED"], default=None)


class CreateOrder(Command, part_of="Order", domain=domain):
    name: str = field(max_length=100)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
