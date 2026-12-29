"""Split Order into Order and Shipment, linked by identity and an event.

Usage:
    from split_order_after.domain import PlaceOrder, domain

    with domain.domain_context():
        # Places the order, which starts its shipment.
        domain.process(
            PlaceOrder(order_id="ORD-001", customer_id="CUST-1", total=100.0)
        )
"""

from datetime import datetime
from decimal import Decimal

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    current_domain,
    handle,
    invariant,
)
from protean.exceptions import ObjectNotFoundError, ValidationError
from protean.fields import field

domain = Domain(name="ecommerce")

# Both run in-process, as in a test. OrderPlaced reaches the event handler when the
# order's unit of work commits. StartShipment reaches its handler as soon as it is
# issued. In production, the server processes both asynchronously.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class PlaceOrder(Command, part_of="Order"):
    """A request to place an order under an id the caller chooses."""

    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)


class StartShipment(Command, part_of="Shipment"):
    """A request to start the shipment for a placed order."""

    order_id: str = field(max_length=36)


class OrderPlaced(Event, part_of="Order"):
    """Raised when an order is placed."""

    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)


class Order(Aggregate):
    """A customer's purchase."""

    customer_id: str
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="draft")

    items: list["OrderItem"] = field(default_factory=list)
    discounts: list["Discount"] = field(default_factory=list)
    gift_wraps: list["GiftWrap"] = field(default_factory=list)

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: Decimal) -> "Order":
        order = cls(id=order_id, customer_id=customer_id, total=total, status="placed")
        order.raise_(
            OrderPlaced(order_id=order.id, customer_id=customer_id, total=total)
        )
        return order

    @invariant.post
    def total_must_not_be_negative(self) -> None:
        if self.total < 0:
            raise ValidationError({"total": ["Order total cannot be negative"]})


class OrderItem(Entity, part_of="Order"):
    """A line on the order."""

    product_id: str
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)


class Discount(Entity, part_of="Order"):
    """A discount applied to the order."""

    code: str = field(max_length=50)
    amount: Decimal = field(precision=19, scale=4, min_value=0)


class GiftWrap(Entity, part_of="Order"):
    """A gift-wrap request on the order."""

    style: str = field(max_length=50)


class Shipment(Aggregate):
    """The delivery of one order.

    The shipment's identity is its order's `order_id`. An order has one shipment.
    """

    order_id: str = field(identifier=True, max_length=36)
    status: str = field(max_length=20, default="pending")

    packages: list["Package"] = field(default_factory=list)
    tracking_events: list["TrackingEvent"] = field(default_factory=list)
    delivery_attempts: list["DeliveryAttempt"] = field(default_factory=list)

    @classmethod
    def start(cls, order_id: str) -> "Shipment":
        return cls(order_id=order_id, status="pending")

    @invariant.post
    def cannot_be_delivered_before_it_is_packed(self) -> None:
        if self.delivery_attempts and not self.packages:
            raise ValidationError(
                {
                    "delivery_attempts": [
                        "A shipment cannot be delivered before it is packed"
                    ]
                }
            )


class Package(Entity, part_of="Shipment"):
    """A physical package prepared for the order."""

    weight_kg: float = field(min_value=0.0)


class TrackingEvent(Entity, part_of="Shipment"):
    """A carrier tracking update for the shipment."""

    status: str = field(max_length=50)
    note: str | None = field(max_length=200, default=None)


class DeliveryAttempt(Entity, part_of="Shipment"):
    """One attempt to deliver the shipment."""

    attempted_at: datetime | None = None
    outcome: str = field(max_length=50)


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order.place(command.order_id, command.customer_id, command.total)
        current_domain.repository_for(Order).add(order)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    """Handles the commands that change a Shipment."""

    @handle(StartShipment)
    def start_shipment(self, command: StartShipment) -> None:
        repository = current_domain.repository_for(Shipment)
        try:
            repository.get(command.order_id)
        except ObjectNotFoundError:
            repository.add(Shipment.start(command.order_id))
        else:
            # The shipment is already open. A redelivered OrderPlaced reissues
            # StartShipment, and starting over would throw away whatever
            # progress the shipment has made since.
            return


class ShipmentInitiation(EventHandler, part_of=Order):
    """Asks Shipment to start a shipment for each placed order."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        current_domain.process(StartShipment(order_id=event.order_id))


domain.init()
