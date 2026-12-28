"""Handlers that convert ``OrderItemPayload`` to ``OrderItem`` at several sites."""

from protean import CommandHandler, handle
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    Order,
    OrderItem,
    PlaceOrder,
)


class SecondHandler(CommandHandler, part_of=Order):
    def accept(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class FirstHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def replace(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)

    def place(self, command: PlaceOrder):
        first = OrderItem.from_value_object(command.item)
        second = OrderItem.from_value_object(command.item)
        return first, second
