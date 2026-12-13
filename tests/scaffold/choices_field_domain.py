"""An Order slice whose aggregate holds a ``choices`` field, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)
    status = String(max_length=20, choices=["OPEN", "CLOSED"])


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
