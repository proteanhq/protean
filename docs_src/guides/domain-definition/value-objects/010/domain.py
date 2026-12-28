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

domain = Domain(name="Ordering")


# --8<-- [start:payload]
class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"]


class OrderItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1)
    gift_note: str | None = None


class OrderItemPayload(ValueObject):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemPayload]


# --8<-- [end:payload]


# --8<-- [start:handler]
class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> Order:
        items = [OrderItem.from_value_object(item) for item in command.items]
        return Order(customer_id=command.customer_id, items=items)


# --8<-- [end:handler]

domain.init()
