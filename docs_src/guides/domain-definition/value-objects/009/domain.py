import decimal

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


# --8<-- [start:derive]
class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)


# A VO mirroring OrderItem's fields
class OrderItemVO(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)


# --8<-- [end:derive]


# --8<-- [start:custom]
class OrderItemPayload(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)


# --8<-- [end:custom]


# --8<-- [start:command]
class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemVO] = field(default_factory=list)


# --8<-- [end:command]


# --8<-- [start:handler]
class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(customer_id=command.customer_id, items=items)
        return order


# --8<-- [end:handler]

domain.init()
