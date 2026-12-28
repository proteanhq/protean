# --8<-- [start:flagged]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    ValueObject,
    handle,
)
from protean.fields import field

domain = Domain(name="app")


class Order(Aggregate):
    items: list["OrderItem"]


class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)
    quantity: int


class OrderItemPayload(ValueObject):
    sku: str = field(max_length=50)  # `max_length` is 20 on OrderItem
    # `quantity` is missing


class PlaceOrder(Command, part_of=Order):
    items: list[OrderItemPayload]


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> Order:
        items = [OrderItem.from_value_object(item) for item in command.items]
        return Order(items=items)


# --8<-- [end:flagged]

domain.init()
