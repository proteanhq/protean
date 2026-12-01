"""Hold the order and fulfilment concerns in one oversized Order aggregate.

Order holds more child entities than the default `aggregate_size_limit` allows.
`check` reports AGGREGATE_TOO_LARGE for Order. The split version in split_order_after.py
moves fulfilment into a Shipment aggregate.

Usage:
    from split_order_before import PlaceOrder, domain

    domain.init(traverse=False)
    # `check` reports AGGREGATE_TOO_LARGE for Order.
"""

from decimal import Decimal as D

from protean import Domain, handle, invariant
from protean.exceptions import ValidationError
from protean.fields import (
    DateTime,
    Decimal,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
)

domain = Domain(__file__, "ecommerce")


@domain.command(part_of="Order")
class PlaceOrder:
    """A request to place an order under an id the caller chooses."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class Order:
    """A customer's purchase and its delivery."""

    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, default=0)
    status: String(default="draft")

    items = HasMany("OrderItem")
    discounts = HasMany("Discount")
    gift_wraps = HasMany("GiftWrap")

    packages = HasMany("Package")
    tracking_events = HasMany("TrackingEvent")
    delivery_attempts = HasMany("DeliveryAttempt")

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: D) -> "Order":
        return cls(id=order_id, customer_id=customer_id, total=total, status="placed")

    @invariant.post
    def total_must_not_be_negative(self) -> None:
        if self.total < 0:
            raise ValidationError({"total": ["Order total cannot be negative"]})


@domain.entity(part_of="Order")
class OrderItem:
    """A line on the order."""

    product_id: Identifier(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)


@domain.entity(part_of="Order")
class Discount:
    """A discount applied to the order."""

    code: String(required=True, max_length=50)
    amount: Decimal(precision=19, scale=4, required=True, min_value=0)


@domain.entity(part_of="Order")
class GiftWrap:
    """A gift-wrap request on the order."""

    style: String(required=True, max_length=50)


@domain.entity(part_of="Order")
class Package:
    """A physical package prepared for the order."""

    weight_kg: Float(required=True, min_value=0.0)


@domain.entity(part_of="Order")
class TrackingEvent:
    """A carrier tracking update for the order."""

    status: String(required=True, max_length=50)
    note: String(max_length=200)


@domain.entity(part_of="Order")
class DeliveryAttempt:
    """One attempt to deliver the order."""

    attempted_at: DateTime()
    outcome: String(required=True, max_length=50)


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order.place(command.order_id, command.customer_id, command.total)
        domain.repository_for(Order).add(order)
