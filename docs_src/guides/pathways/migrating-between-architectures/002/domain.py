from typing import Any

from fastapi import FastAPI

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    Projection,
    Projector,
    current_domain,
    handle,
)
from protean.fields import auto, field
from protean.integrations.fastapi import DomainContextMiddleware

domain = Domain(
    name="Shop",
    config={"command_processing": "sync", "event_processing": "sync"},
)


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1, default=1)


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    status: str = "draft"
    total: float | None = None
    items: list[OrderItem] = field(default_factory=list)

    def add_item(self, product_id, quantity=1):
        self.items.append(OrderItem(product_id=product_id, quantity=quantity))

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total=self.total,
                item_count=len(self.items),
            )
        )


# --8<-- [start:command-handler]
# 1. Define the command
class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[Any]
    total: float


# 2. Create a command handler
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(
            customer_id=command.customer_id,
            total=command.total,
        )
        for item in command.items:
            order.add_item(**item)
        order.place()
        current_domain.repository_for(Order).add(order)


# --8<-- [end:command-handler]


# --8<-- [start:endpoint]
app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


@app.post("/orders", status_code=201)
async def create_order(payload: dict):
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}


# --8<-- [end:endpoint]


# --8<-- [start:event]
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    total: float | None = None
    item_count: int | None = None


# --8<-- [end:event]


# --8<-- [start:projection]
# Define a read model
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    total: float | None = None
    status: str | None = None
    item_count: int | None = None


# Populate it with a projector
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced):
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id,
                customer_id=event.customer_id,
                total=event.total,
                status="placed",
                item_count=event.item_count,
            )
        )


# --8<-- [end:projection]

domain.init()
