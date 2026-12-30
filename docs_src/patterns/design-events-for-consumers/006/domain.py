import datetime
from typing import Any

from protean import Aggregate, Command, CommandHandler, Domain, Entity, Event, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="CrossAggregateEventData")
domain.config["command_processing"] = "sync"


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_name: str
    customer_email: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


# --8<-- [start:place]
class PlaceOrder(Command, part_of="Order"):
    order_id: OrderId
    customer_name: str
    customer_email: str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0

    def place(self, customer_name: str, customer_email: str):
        self.status = "placed"
        # Include customer data in the event -- the handler passes it in
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_name=customer_name,
                customer_email=customer_email,
                items=[item.to_dict() for item in self.items],
                total=self.total,
                placed_at=datetime.datetime.now(datetime.UTC),
            )
        )


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # Command carries the cross-aggregate data
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.place(
            customer_name=command.customer_name,
            customer_email=command.customer_email,
        )
        repo.add(order)


# --8<-- [end:place]

domain.init()
