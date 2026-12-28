"""A handler that converts a payload built by ``value_object_from_entity()``."""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    handle,
    value_object_from_entity,
)
from protean.fields import field


class Order(Aggregate):
    note: str | None = None


class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)


Payload = value_object_from_entity(OrderItem)


class PlaceOrder(Command, part_of=Order):
    item: Payload


class Handler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)
