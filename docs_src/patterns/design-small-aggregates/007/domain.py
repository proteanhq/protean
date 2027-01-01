from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="SmallAggregatesTwoAggregateRule")
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


# --8<-- [start:order]
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    items: list[Any]  # Each item: product_id, quantity


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    status: str = "draft"

    def place(self):
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be placed"]})

        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
            )
        )


# --8<-- [end:order]


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)


# --8<-- [start:split]
# Pattern: one aggregate per handler, an event and a command for the rest
class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    items: list[Any]


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order_repo = current_domain.repository_for(Order)
        order = Order.from_dict({"order_id": command.order_id, "items": command.items})
        order.place()  # Raises OrderPlaced event
        order_repo.add(order)


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available: int = 0
    reserved: int = 0
    applied_order_ids: list[OrderId] = field(default_factory=list)

    def reserve(self, order_id, quantity):
        self.available -= quantity
        self.reserved += quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class ReserveStock(Command, part_of=Inventory):
    order_id: OrderId
    product_id: str
    quantity: int


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # One ReserveStock per product, so the order id alone marks it applied
        quantities: dict[str, int] = {}
        for item in event.items:
            product_id = item["product_id"]
            quantities[product_id] = quantities.get(product_id, 0) + item["quantity"]

        for product_id, quantity in quantities.items():
            current_domain.process(
                ReserveStock(
                    order_id=event.order_id,
                    product_id=product_id,
                    quantity=quantity,
                )
            )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReserveStock)
    def reserve_stock(self, command: ReserveStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        if command.order_id in inventory.applied_order_ids:
            return  # This order was already applied
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)


# --8<-- [end:split]

domain.init()
