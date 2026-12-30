# --8<-- [start:aggregate]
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

domain = Domain(name="ThinHandlersRefunds")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int | None = field(min_value=1, default=None)
    unit_price: float | None = None


type OrderId = str


class RequestRefund(Command, part_of="Order"):
    order_id: OrderId
    amount: float | None = None
    reason: str | None = None


class RefundRequested(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    amount: float | None = None
    reason: str | None = None


class ShipmentInterceptRequested(Event, part_of="Order"):
    order_id: OrderId
    tracking_number: str | None = None


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
    partial_refund_amount: float = 0.0
    refund_amount: float | None = None
    refund_reason: str | None = None
    refund_requested_at: datetime | None = None
    delivered_at: datetime | None = None
    tracking_number: str | None = None

    REFUND_WINDOW_DAYS = 30

    def request_refund(self, amount: float | None = None, reason: str = "") -> None:
        """Request a refund for this order."""
        self._validate_refund_eligibility()

        refund_amount = self._calculate_refund_amount(amount)
        needs_intercept = self._needs_shipment_intercept()

        self.status = "refund_requested"
        self.refund_amount = refund_amount
        self.refund_requested_at = datetime.now(UTC)
        self.refund_reason = reason

        self.raise_(
            RefundRequested(
                order_id=self.order_id,
                customer_id=self.customer_id,
                amount=refund_amount,
                reason=reason,
            )
        )

        if needs_intercept:
            self.raise_(
                ShipmentInterceptRequested(
                    order_id=self.order_id,
                    tracking_number=self.tracking_number,
                )
            )

    def _validate_refund_eligibility(self) -> None:
        """Check if this order can be refunded."""
        if self.status not in ("shipped", "delivered"):
            raise ValidationError(
                {"status": ["Only shipped or delivered orders can be refunded"]}
            )

        if self.delivered_at:
            days_since = (datetime.now(UTC) - self.delivered_at).days
            if days_since > self.REFUND_WINDOW_DAYS:
                raise ValidationError(
                    {
                        "timing": [
                            f"Refund window has expired ({self.REFUND_WINDOW_DAYS} days)"
                        ]
                    }
                )

    def _calculate_refund_amount(self, requested_amount: float | None = None) -> float:
        """Calculate the actual refund amount."""
        max_refundable = self.total - self.partial_refund_amount
        if max_refundable <= 0:
            raise ValidationError({"amount": ["Nothing is left to refund"]})

        if requested_amount is None:
            return max_refundable

        if requested_amount <= 0:
            raise ValidationError({"amount": ["Refund amount must be positive"]})

        return min(requested_amount, max_refundable)

    def _needs_shipment_intercept(self) -> bool:
        """Check if we need to intercept the shipment."""
        return self.status == "shipped" and not self.delivered_at


# --8<-- [end:aggregate]


# --8<-- [start:handler]
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(RequestRefund)
    def request_refund(self, command: RequestRefund):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.request_refund(
            amount=command.amount,
            reason=command.reason,
        )
        repo.add(order)


# --8<-- [end:handler]

domain.init()
