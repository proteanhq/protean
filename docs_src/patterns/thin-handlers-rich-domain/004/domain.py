# --8<-- [start:event_handler]
from collections import defaultdict
from typing import Any

from protean import Aggregate, Domain, Event, EventHandler, current_domain, handle
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="warehouse")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    status: str = "draft"


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    items: list[dict[str, Any]] = field(default_factory=list)


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available: int = 0
    reserved: int = 0
    reserved_for: list[OrderId] = field(default_factory=list)

    def reserve(self, order_id: str, quantities: list[int]) -> None:
        """Reserve stock for an order's lines, once per order."""
        if order_id in self.reserved_for:
            return

        if not quantities:
            raise ValidationError({"quantity": ["An order needs at least one line"]})

        for quantity in quantities:
            if quantity <= 0:
                raise ValidationError(
                    {"quantity": [f"Line quantity {quantity} is not positive"]}
                )

        total = sum(quantities)
        if total > self.available:
            raise ValidationError(
                {"quantity": [f"Only {self.available} units of {self.product_id} left"]}
            )

        self.available -= total
        self.reserved += total
        self.reserved_for = [*self.reserved_for, order_id]


# Thin event handler
class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="warehouse::order",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # reserve() runs once per order, so each product's lines go in one call
        quantities = defaultdict(list)
        for item in event.items:
            quantities[item["product_id"]].append(item["quantity"])

        repo = current_domain.repository_for(Inventory)
        for product_id, product_quantities in quantities.items():
            inventory = repo.get(product_id)
            inventory.reserve(order_id=event.order_id, quantities=product_quantities)
            repo.add(inventory)


# --8<-- [end:event_handler]

domain.init()
