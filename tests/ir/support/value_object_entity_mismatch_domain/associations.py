"""An aggregate with association fields, and a payload that carries a value for each."""

from protean import Aggregate, Command, CommandHandler, Entity, ValueObject, handle
from protean.fields import field
from protean.fields.association import _Reference


class Vendor(Aggregate):
    name: str


class Order(Aggregate):
    vendor = _Reference(Vendor)
    items: list["OrderItem"] = field(default_factory=list)
    gift_wrap: "GiftWrap | None" = None


class OrderItem(Entity, part_of=Order):
    sku: str


class GiftWrap(Entity, part_of=Order):
    colour: str


class OrderItemPayload(ValueObject):
    sku: str


class GiftWrapPayload(ValueObject):
    colour: str


class OrderPayload(ValueObject):
    vendor_id: str
    items: list[OrderItemPayload]
    gift_wrap: GiftWrapPayload


class PlaceOrder(Command, part_of=Order):
    order: OrderPayload


class Handler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        return Order.from_value_object(command.order)
