"""An Order slice whose aggregate holds a value object field, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event, ValueObject
from protean.fields import field

domain = Domain(name="Ordering", root_path=".")


class Address(ValueObject, domain=domain):
    city: str = field(max_length=50)


class OrderCreated(Event, part_of="Order", domain=domain):
    name: str = field(max_length=100)


class Order(Aggregate, domain=domain):
    name: str = field(max_length=100)
    shipping: Address | None = None


class CreateOrder(Command, part_of="Order", domain=domain):
    name: str = field(max_length=100)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
