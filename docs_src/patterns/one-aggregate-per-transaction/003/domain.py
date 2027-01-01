from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="OneAggregatePerTransactionFulfillment")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)
    total: float = 0.0
    status: str = field(max_length=20, default="new")

    def place(self):
        self.status = "placed"
        self.total = sum(item["price"] * item["quantity"] for item in self.items)
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                items=self.items,
                total=self.total,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]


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


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReserveStock)
    def reserve_stock(self, command: ReserveStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        if command.order_id in inventory.applied_order_ids:
            return
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)


# --8<-- [start:loyalty]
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


# --8<-- [end:loyalty]


class LoyaltyCommandHandler(CommandHandler, part_of=CustomerLoyalty):
    @handle(AwardPoints)
    def award_points(self, command: AwardPoints):
        repo = current_domain.repository_for(CustomerLoyalty)
        loyalty = repo.get(command.customer_id)
        if command.order_id in loyalty.applied_order_ids:
            return
        loyalty.add_points(command.order_id, command.points)
        repo.add(loyalty)


# --8<-- [start:notification]
class Notification(Aggregate):
    notification_id: str = auto(identifier=True, max_length=255)
    recipient_id: str
    template: str = field(max_length=50)
    data: dict[str, Any] = field(default_factory=dict)


class SendConfirmation(Command, part_of=Notification):
    order_id: OrderId
    recipient_id: str
    total: float


# --8<-- [end:notification]


class NotificationCommandHandler(CommandHandler, part_of=Notification):
    @handle(SendConfirmation)
    def send_confirmation(self, command: SendConfirmation):
        repo = current_domain.repository_for(Notification)
        # One confirmation per order: the order id names the notification
        notification_id = f"confirmation-{command.order_id}"
        if repo.query.filter(notification_id=notification_id).all().items:
            return
        notification = Notification(
            notification_id=notification_id,
            recipient_id=command.recipient_id,
            template="order_confirmation",
            data={"order_id": command.order_id, "total": command.total},
        )
        repo.add(notification)


# --8<-- [start:pipeline]
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        repo = current_domain.repository_for(Order)
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
            items=command.items,
        )
        order.place()
        repo.add(order)
        # OrderPlaced event is raised by order.place()


# Each downstream concern handles the event independently.
# Each handler stays with Order and issues a command to its own aggregate.
class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced):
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


class LoyaltyEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def award_points(self, event: OrderPlaced):
        current_domain.process(
            AwardPoints(
                order_id=event.order_id,
                customer_id=event.customer_id,
                points=int(event.total),
            )
        )


class NotificationEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def send_confirmation(self, event: OrderPlaced):
        current_domain.process(
            SendConfirmation(
                order_id=event.order_id,
                recipient_id=event.customer_id,
                total=event.total,
            )
        )


# --8<-- [end:pipeline]

domain.init()
