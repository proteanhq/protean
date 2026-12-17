"""Split Order into Order and Shipment, linked by identity and an event.

Usage:
    from split_order_after.domain import PlaceOrder, domain

    with domain.domain_context():
        # Places the order, which starts its shipment.
        domain.process(
            PlaceOrder(order_id="ORD-001", customer_id="CUST-1", total=100.0)
        )
"""

from decimal import Decimal as D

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
from protean.fields import (
    DateTime,
    Decimal,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
)

domain = Domain(name="ecommerce")

# Both run in-process, as in a test. OrderPlaced reaches the event handler when the
# order's unit of work commits. StartShipment reaches its handler as soon as it is
# issued. In production, the server processes both asynchronously.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class PlaceOrder(Command, part_of="Order"):
    """A request to place an order under an id the caller chooses."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


class StartShipment(Command, part_of="Shipment"):
    """A request to start the shipment for a placed order."""

    order_id: Identifier(required=True)


class OrderPlaced(Event, part_of="Order"):
    """Raised when an order is placed."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


class Order(Aggregate):
    """A customer's purchase."""

    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, default=0)
    status: String(default="draft")

    items = HasMany("OrderItem")
    discounts = HasMany("Discount")
    gift_wraps = HasMany("GiftWrap")

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: D) -> "Order":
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

    product_id: Identifier(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)


class Discount(Entity, part_of="Order"):
    """A discount applied to the order."""

    code: String(required=True, max_length=50)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


class GiftWrap(Entity, part_of="Order"):
    """A gift-wrap request on the order."""

    style: String(required=True, max_length=50)


class Shipment(Aggregate):
    """The delivery of one order.

    The shipment's identity is its order's `order_id`. An order has one shipment.
    """

    order_id: Identifier(identifier=True)
    status: String(default="pending")

    packages = HasMany("Package")
    tracking_events = HasMany("TrackingEvent")
    delivery_attempts = HasMany("DeliveryAttempt")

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

    weight_kg: Float(required=True, min_value=0.0)


class TrackingEvent(Entity, part_of="Shipment"):
    """A carrier tracking update for the shipment."""

    status: String(required=True, max_length=50)
    note: String(max_length=200)


class DeliveryAttempt(Entity, part_of="Shipment"):
    """One attempt to deliver the shipment."""

    attempted_at: DateTime()
    outcome: String(required=True, max_length=50)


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
