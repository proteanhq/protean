"""An Order slice with two authored events, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


class OrderRenamed(Event, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
