# --8<-- [start:after]
from datetime import UTC, datetime

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    current_domain,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="EncapsulateStateChangesOrders")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int | None = field(min_value=1, default=None)
    unit_price: float | None = None


type OrderId = str


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    tracking_number: str


class OrderCancelled(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    reason: str | None = None


class OrderPaid(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    total: float | None = None


class ShipOrder(Command, part_of="Order"):
    order_id: OrderId
    tracking_number: str


class CancelOrder(Command, part_of="Order"):
    order_id: OrderId
    reason: str | None = None


class PayOrder(Command, part_of="Order"):
    order_id: OrderId


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
    shipped_at: datetime | None = None
    tracking_number: str | None = None
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None

    def ship(self, tracking_number: str) -> None:
        """Ship this order with the given tracking number."""
        if self.status != "paid":
            raise ValidationError({"status": ["Only paid orders can be shipped"]})

        if not self.items:
            raise ValidationError({"items": ["Cannot ship an order with no items"]})

        self.status = "shipped"
        self.shipped_at = datetime.now(UTC)
        self.tracking_number = tracking_number

        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                customer_id=self.customer_id,
                tracking_number=tracking_number,
            )
        )

    def cancel(self, reason: str) -> None:
        """Cancel this order with the given reason."""
        if self.status in ("shipped", "cancelled"):
            raise ValidationError(
                {"status": ["Cannot cancel a shipped or already cancelled order"]}
            )

        self.status = "cancelled"
        self.cancelled_at = datetime.now(UTC)
        self.cancellation_reason = reason

        self.raise_(
            OrderCancelled(
                order_id=self.order_id,
                customer_id=self.customer_id,
                reason=reason,
            )
        )

    def pay(self) -> None:
        """Mark this order as paid."""
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be paid"]})

        self.status = "paid"

        self.raise_(
            OrderPaid(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total=self.total,
            )
        )


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship(command.tracking_number)
        repo.add(order)

    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.cancel(command.reason)
        repo.add(order)

    @handle(PayOrder)
    def pay_order(self, command: PayOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.pay()
        repo.add(order)


# --8<-- [end:after]

import pytest


@pytest.fixture
def test_domain():
    domain.init()
    with domain.domain_context():
        yield domain


# --8<-- [start:tests]
class TestOrderShipping:
    def test_shipping_a_paid_order(self, test_domain):
        order = Order(
            customer_id="cust-1",
            items=[OrderItem(product_id="prod-1", quantity=1, unit_price=10.0)],
            status="paid",
        )

        order.ship(tracking_number="TRK-123")

        assert order.status == "shipped"
        assert order.tracking_number == "TRK-123"
        assert order.shipped_at is not None
        assert len(order._events) == 1
        assert isinstance(order._events[0], OrderShipped)

    def test_cannot_ship_unpaid_order(self, test_domain):
        order = Order(
            customer_id="cust-1",
            items=[OrderItem(product_id="prod-1", quantity=1, unit_price=10.0)],
            status="draft",
        )

        with pytest.raises(ValidationError) as exc:
            order.ship(tracking_number="TRK-123")

        assert "Only paid orders can be shipped" in str(exc.value)
        assert order.status == "draft"  # State unchanged

    def test_cannot_ship_empty_order(self, test_domain):
        order = Order(customer_id="cust-1", status="paid")

        with pytest.raises(ValidationError) as exc:
            order.ship(tracking_number="TRK-123")

        assert "Cannot ship an order with no items" in str(exc.value)


# --8<-- [end:tests]

domain.init()
