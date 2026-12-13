"""An Order slice whose aggregate holds a value object field, which the grammar cannot carry."""

from protean import Aggregate, Command, Domain, Event, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class Address(ValueObject, domain=domain):
    city = String(max_length=50, required=True)


class OrderCreated(Event, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)
    shipping = ValueObjectField(Address)


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
