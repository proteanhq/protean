"""An Order slice whose aggregate declares an ``auto()`` field of its own."""

from protean import Aggregate, Command, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Ordering", root_path=".")


class Order(Aggregate, domain=domain):
    name: str = field(max_length=100)
    sequence: str = auto()


class OrderCreated(Event, part_of=Order, domain=domain):
    order_id: str
    name: str = field(max_length=100)


class CreateOrder(Command, part_of=Order, domain=domain):
    name: str = field(max_length=100)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
