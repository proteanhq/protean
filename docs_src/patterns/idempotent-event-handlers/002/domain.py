# --8<-- [start:notification_imports]
import datetime
from typing import Any, cast

# --8<-- [end:notification_imports]
from protean import Aggregate, Domain, Entity, Event, EventHandler, Repository, handle

# --8<-- [start:inventory_imports]
from protean.exceptions import ValidationError

# --8<-- [end:inventory_imports]
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="IdempotentWorkedExamples")


type OrderId = str


# The same Order and OrderPlaced as in 001/domain.py, which the page shows.
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_name: str | None = None
    total: float
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_name: str | None = None
    total: float
    items: list[dict[str, Any]] = field(default_factory=list)
    placed_at: datetime.datetime | None = None


# --8<-- [start:loyalty]
class PointTransaction(Entity, part_of="CustomerLoyalty"):
    source_id: OrderId
    amount: int
    type: str


class CustomerLoyalty(Aggregate):
    customer_id: str = auto(identifier=True)
    points: int = 0
    point_transactions: list[PointTransaction] = field(
        via="customer_loyalty_customer_id", default_factory=list
    )

    def award_points(self, order_id: str, amount: int) -> None:
        """Award loyalty points for an order, idempotently."""
        # Check if points were already awarded for this order
        for txn in self.point_transactions:
            if txn.source_id == order_id:
                return  # Already awarded

        self.points += amount
        self.point_transactions.append(
            PointTransaction(
                source_id=order_id,
                amount=amount,
                type="earned",
            )
        )


class LoyaltyEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def award_points(self, event: OrderPlaced):
        repo = current_domain.repository_for(CustomerLoyalty)
        loyalty = repo.get(event.customer_id)
        # The aggregate method handles idempotency internally
        loyalty.award_points(
            order_id=event.order_id,
            amount=int(event.total),
        )
        repo.add(loyalty)


# --8<-- [end:loyalty]


# --8<-- [start:inventory]
class InventoryReserved(Event, part_of="Inventory"):
    product_id: str
    order_id: OrderId
    quantity: int


class Reservation(Entity, part_of="Inventory"):
    order_id: OrderId
    quantity: int


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available_quantity: int = 0
    reservations: list[Reservation] = field(
        via="inventory_product_id", default_factory=list
    )

    def reserve(self, order_id: str, quantity: int) -> None:
        """Reserve inventory for an order, idempotently."""
        # Check if already reserved for this order
        for reservation in self.reservations:
            if reservation.order_id == order_id:
                return  # Already reserved

        if self.available_quantity < quantity:
            raise ValidationError(
                {
                    "quantity": [
                        f"Insufficient inventory. Available: {self.available_quantity}"
                    ]
                }
            )

        self.available_quantity -= quantity
        self.reservations.append(
            Reservation(
                order_id=order_id,
                quantity=quantity,
            )
        )

        self.raise_(
            InventoryReserved(
                product_id=self.product_id,
                order_id=order_id,
                quantity=quantity,
            )
        )


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        # One reservation per product: an order can list a product twice
        quantities: dict[str, int] = {}
        for item in event.items:
            product_id = item["product_id"]
            quantities[product_id] = quantities.get(product_id, 0) + item["quantity"]

        for product_id, quantity in quantities.items():
            inventory = repo.get(product_id)
            inventory.reserve(order_id=event.order_id, quantity=quantity)
            repo.add(inventory)


# --8<-- [end:inventory]


# --8<-- [start:notification]
class Notification(Aggregate):
    notification_id: str = auto(identifier=True)
    recipient_id: str
    type: str
    source_event_id: str
    status: str = "pending"
    sent_at: datetime.datetime | None = None

    def mark_sent(self) -> None:
        self.status = "sent"
        self.sent_at = datetime.datetime.now(datetime.UTC)


class NotificationRepository(Repository, part_of=Notification):
    def find_by_source_event_id(self, event_id: str) -> Notification | None:
        return self.query.filter(source_event_id=event_id).first

    def pending(self) -> list[Notification]:
        return self.query.filter(status="pending").all().items


class NotificationEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def send_confirmation(self, event: OrderPlaced):
        repo = cast(NotificationRepository, current_domain.repository_for(Notification))

        # Use event ID as the deduplication key
        event_id = event._metadata.headers.id
        existing = repo.find_by_source_event_id(event_id)

        if existing and existing.status == "sent":
            return  # Already sent

        if not existing:
            notification = Notification(
                recipient_id=event.customer_id,
                type="order_confirmation",
                source_event_id=event_id,
                status="pending",
            )
            repo.add(notification)

        # The actual sending happens in a separate process
        # that picks up pending notifications


# --8<-- [end:notification]


# --8<-- [start:sender]
def send_email(recipient_id: str, template: str) -> None:
    """Hand the message to your email provider."""
    print(f"Sending {template} to {recipient_id}")


def send_pending_notifications() -> None:
    repo = cast(NotificationRepository, current_domain.repository_for(Notification))
    for notification in repo.pending():
        send_email(notification.recipient_id, notification.type)
        # Marked as sent, so the next run and a redelivered event both skip it
        notification.mark_sent()
        repo.add(notification)


# --8<-- [end:sender]

domain.init()
