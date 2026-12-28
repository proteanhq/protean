"""A handler that inherits its conversion from a mixin that is not registered."""

from protean import CommandHandler, handle
from tests.ir.support.value_object_entity_mismatch_domain.elements import (
    Order,
    OrderItem,
    PlaceOrder,
)


class PlacesItems:
    def place(self, command: PlaceOrder):
        return OrderItem.from_value_object(command.item)


class InheritsTheCall(PlacesItems, CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def accept(self, command: PlaceOrder):
        return self.place(command)
