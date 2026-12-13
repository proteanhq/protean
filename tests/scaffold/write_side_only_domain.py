"""The Order slice with no projection or projector."""

from protean import Aggregate, Command, Domain, Event
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    order_id = String(max_length=None, required=True)
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
