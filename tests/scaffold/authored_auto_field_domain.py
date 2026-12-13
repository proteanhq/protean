"""An Order slice whose aggregate declares an ``Auto`` field of its own."""

from protean import Aggregate, Command, Domain, Event
from protean.fields.simple import Auto, String

domain = Domain(name="Ordering", root_path=".")


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)
    sequence = Auto(increment=True)


class OrderCreated(Event, part_of=Order, domain=domain):
    order_id = String(max_length=None, required=True)
    name = String(max_length=100, required=True)


class CreateOrder(Command, part_of=Order, domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
