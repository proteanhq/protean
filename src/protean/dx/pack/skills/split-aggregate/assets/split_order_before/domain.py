"""Hold the order and fulfilment concerns in one oversized Order aggregate.

Order holds more child entities than the default `aggregate_size_limit` allows.
`check` reports AGGREGATE_TOO_LARGE for Order. The split version in split_order_after/domain.py
moves fulfilment into a Shipment aggregate.

Usage:
    from split_order_before.domain import PlaceOrder, domain

    # `check` reports AGGREGATE_TOO_LARGE for Order.
"""

from datetime import datetime
from decimal import Decimal

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="ecommerce")


class PlaceOrder(Command, part_of="Order"):
    """A request to place an order under an id the caller chooses."""

    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)


class Order(Aggregate):
    """A customer's purchase and its delivery."""

    customer_id: str
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="draft")

    items: list["OrderItem"] = field(default_factory=list)
    discounts: list["Discount"] = field(default_factory=list)
    gift_wraps: list["GiftWrap"] = field(default_factory=list)

    packages: list["Package"] = field(default_factory=list)
    tracking_events: list["TrackingEvent"] = field(default_factory=list)
    delivery_attempts: list["DeliveryAttempt"] = field(default_factory=list)

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: Decimal) -> "Order":
        return cls(id=order_id, customer_id=customer_id, total=total, status="placed")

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


class Package(Entity, part_of="Order"):
    """A physical package prepared for the order."""

    weight_kg: float = field(min_value=0.0)


class TrackingEvent(Entity, part_of="Order"):
    """A carrier tracking update for the order."""

    status: str = field(max_length=50)
    note: str | None = field(max_length=200, default=None)


class DeliveryAttempt(Entity, part_of="Order"):
    """One attempt to deliver the order."""

    attempted_at: datetime | None = None
    outcome: str = field(max_length=50)


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order.place(command.order_id, command.customer_id, command.total)
        domain.repository_for(Order).add(order)


domain.init()
