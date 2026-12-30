from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    apply,
    current_domain,
    handle,
)
from protean.fields import field

domain = Domain(name="Shipping")


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class InventoryReserved(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    customer_id: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "NEW"

    @apply
    def when_placed(self, event: OrderPlaced) -> None:
        self.id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.items
        self.status = "PLACED"

    @apply
    def when_reserved(self, event: InventoryReserved) -> None:
        self.status = "RESERVED"


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class ReserveInventory(Command, part_of=Order):
    order_id: str


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        order = Order()
        order.raise_(
            OrderPlaced(
                order_id=order.id,
                customer_id=command.customer_id,
                items=command.items,
            )
        )
        current_domain.repository_for(Order).add(order)
        return order.id

    @handle(ReserveInventory)
    def reserve(self, command: ReserveInventory):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.raise_(InventoryReserved(order_id=order.id))
        repo.add(order)


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced) -> None:
        current_domain.process(ReserveInventory(order_id=event.order_id))


# --8<-- [start:dsl]
from protean.testing import given


def place_and_reserve():
    result = given(Order).process(
        PlaceOrder(customer_id="cust-1", items=[{"sku": "BOOK-1", "qty": 2}]),
        correlation_id="checkout-42",
    )
    assert result.events.types == [OrderPlaced]

    # Group the next command under the same correlation_id
    result.process(
        ReserveInventory(order_id=result.aggregate.id),
        correlation_id="checkout-42",
    )
    return result


# --8<-- [end:dsl]

domain.init()
