from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    ValueObject,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="SmallAggregatesEvents")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)


# --8<-- [start:events]
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    total_amount: float
    items: list[Any]  # Each item: product_id, quantity


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: Money | None = None

    def place(self):
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be placed"]})

        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total_amount=self.total.amount,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
            )
        )


# A separate aggregate, changed only by its own command handler
class CustomerLoyalty(Aggregate):
    customer_id: str = auto(identifier=True)
    points: int = 0
    applied_order_ids: list[OrderId] = field(default_factory=list)

    def add_points(self, order_id, points):
        self.points += points
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class AwardPoints(Command, part_of=CustomerLoyalty):
    order_id: OrderId
    customer_id: str
    points: int


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        current_domain.process(
            AwardPoints(
                order_id=event.order_id,
                customer_id=event.customer_id,
                points=int(event.total_amount),
            )
        )


class LoyaltyCommandHandler(CommandHandler, part_of=CustomerLoyalty):
    @handle(AwardPoints)
    def award_points(self, command: AwardPoints):
        repo = current_domain.repository_for(CustomerLoyalty)
        loyalty = repo.get(command.customer_id)
        if command.order_id in loyalty.applied_order_ids:
            return  # This order was already applied
        loyalty.add_points(command.order_id, command.points)
        repo.add(loyalty)


# --8<-- [end:events]


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)


domain.init()
