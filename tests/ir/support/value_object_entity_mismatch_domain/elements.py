"""Entities, payloads and messages for the VALUE_OBJECT_ENTITY_MISMATCH tests.

``OrderItemPayload`` and ``RefundPayload`` lack the ``quantity`` of ``OrderItem``.
"""

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.core.value_object import _value_object_from_entity
from protean.fields import field


class Order(Aggregate):
    note: str | None = None


class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)
    quantity: int

    @classmethod
    def label(cls, payload):
        return f"{cls.__name__} {payload.sku}"


class OrderItemPayload(ValueObject):
    sku: str = field(max_length=20)


class RefundPayload(ValueObject):
    sku: str = field(max_length=20)


class Parcel(ValueObject):
    item: OrderItemPayload


class PlaceOrder(Command, part_of=Order):
    item: OrderItemPayload
    items: list[OrderItemPayload]
    unique_items: set[OrderItemPayload]
    items_by_sku: dict[str, OrderItemPayload]
    note: str
    notes: list[str]
    generated: _value_object_from_entity(OrderItem)


class OrderPlaced(Event, part_of=Order):
    items: list[OrderItemPayload]


class Unregistered(ValueObject):
    sku: str
