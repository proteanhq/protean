from datetime import UTC, datetime

from protean import Aggregate, Command, CommandHandler, Domain, Entity, Event, handle
from protean.fields import (
    Auto,
    DateTime,
    Float,
    HasMany,
    Identifier,
    Integer,
    List,
    String,
)
from protean.utils.globals import current_domain

domain = Domain(name="CrossAggregateEventData")
domain.config["command_processing"] = "sync"


class OrderItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    customer_name: String(required=True)
    customer_email: String(required=True)
    items: List(required=True)
    total: Float(required=True)
    placed_at: DateTime(required=True)


# --8<-- [start:place]
class PlaceOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: String(required=True)
    customer_email: String(required=True)


class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)
    items = HasMany(OrderItem)
    status: String(default="draft")
    total: Float(default=0.0)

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
                placed_at=datetime.now(UTC),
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
