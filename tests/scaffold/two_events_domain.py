"""An Order slice with two authored events, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event
from protean.fields import field

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    name: str = field(max_length=100)


class OrderRenamed(Event, part_of="Order", domain=domain):
    name: str = field(max_length=100)


class Order(Aggregate, domain=domain):
    name: str = field(max_length=100)


class CreateOrder(Command, part_of="Order", domain=domain):
    name: str = field(max_length=100)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
