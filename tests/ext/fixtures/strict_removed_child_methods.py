"""Fixture: a child list has list methods, and its owner gains no generated ones."""

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

domain = Domain(name="Strict")


class OrderItem(Entity, part_of="Order", domain=domain):
    sku: str


class Order(Aggregate, domain=domain):
    number: str
    items: list[OrderItem] = field(default_factory=list)


item = OrderItem(sku="pen")
order = Order(number="A-1")
order.items.append(item)
order.items.remove(item)
order.add_items(item)  # E: attr-defined
order.remove_items(item)  # E: attr-defined
order.get_one_from_items(sku="pen")  # E: attr-defined
order.filter_items(sku="pen")  # E: attr-defined
