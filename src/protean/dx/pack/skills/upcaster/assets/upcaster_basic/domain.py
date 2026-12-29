"""Evolve two Order events with one upcaster per version step.

Usage:
    from upcaster_basic.domain import domain, OrderPlaced, UpcastOrderPlacedV1ToV2

    with domain.domain_context():
        upcaster = UpcastOrderPlacedV1ToV2()
        result = upcaster.upcast({"order_id": "ORD-1", "amount": 99.99})
        assert result["currency"] == "USD"
"""

from decimal import Decimal

from protean import Aggregate, Domain, Event, Upcaster
from protean.core.aggregate import apply
from protean.fields import auto, field

domain = Domain()


class OrderPlaced(Event, part_of="Order"):
    """Raised when an order is placed."""

    __version__ = 3

    order_id: str
    total_amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)


class OrderConfirmed(Event, part_of="Order"):
    """Raised when an order is confirmed."""

    __version__ = 2

    order_id: str
    confirmed_by: str = field(max_length=100)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    """Treats each order placed before v2 as an order in USD."""

    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    """Carries the order amount over to its v3 name."""

    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data


class UpcastOrderConfirmedV1ToV2(
    Upcaster,
    event_type=OrderConfirmed,
    from_version=1,
    to_version=2,
):
    """Carries the v1 operator over as the person who confirmed the order."""

    def upcast(self, data: dict) -> dict:
        data.pop("legacy_code", None)
        data["confirmed_by"] = data.pop("operator_name")
        return data


class Order(Aggregate, event_sourced=True):
    """A customer's request to buy products."""

    order_id: str = auto(identifier=True)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    currency: str = field(max_length=3, default="USD")
    status: str = field(max_length=20, default="DRAFT")
    confirmed_by: str | None = field(max_length=100, default=None)

    @classmethod
    def place(cls, order_id, total_amount, currency="USD"):
        order = cls(
            order_id=order_id,
            total_amount=total_amount,
            currency=currency,
        )
        order.raise_(
            OrderPlaced(
                order_id=order_id,
                total_amount=total_amount,
                currency=currency,
            )
        )
        return order

    def confirm(self, confirmed_by):
        if self.status == "CONFIRMED":
            raise ValueError("Order is already confirmed")
        self.raise_(OrderConfirmed(order_id=self.order_id, confirmed_by=confirmed_by))

    @apply
    def on_placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
        self.status = "PLACED"

    @apply
    def on_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"
        self.confirmed_by = event.confirmed_by


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        v1_data = {"order_id": "ORD-1", "amount": 99.99}
        v1_to_v2 = UpcastOrderPlacedV1ToV2()
        v2_data = v1_to_v2.upcast(dict(v1_data))
        print(f"v1 -> v2: {v2_data}")

        v2_to_v3 = UpcastOrderPlacedV2ToV3()
        v3_data = v2_to_v3.upcast(dict(v2_data))
        print(f"v2 -> v3: {v3_data}")

        v1_confirmed = {
            "order_id": "ORD-1",
            "legacy_code": "LC-123",
            "operator_name": "Alice",
        }
        confirmed_upcaster = UpcastOrderConfirmedV1ToV2()
        v2_confirmed = confirmed_upcaster.upcast(dict(v1_confirmed))
        print(f"Confirmed v1 -> v2: {v2_confirmed}")

        order = Order.place(
            order_id="ORD-100", total_amount=Decimal("250.00"), currency="EUR"
        )
        print(
            f"\nOrder: {order.order_id}, total={order.total_amount}, currency={order.currency}"
        )
        order.confirm(confirmed_by="Bob")
        print(f"Confirmed by: {order.confirmed_by}, status={order.status}")
