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
from protean import value_object_from_entity


class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)


# Auto-generate a VO mirroring OrderItem's fields
OrderItemVO = value_object_from_entity(OrderItem)
# --8<-- [end:derive]

# --8<-- [start:custom]
OrderItemVO = value_object_from_entity(
    OrderItem,
    name="OrderItemPayload",
    exclude={"internal_notes"},
)
# --8<-- [end:custom]


# --8<-- [start:command]


class OrderItemValueObject(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    internal_notes: str | None = field(max_length=500, default=None)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemValueObject] = field(default_factory=list)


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
