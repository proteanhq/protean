"""Cancel an order through a PUT endpoint that takes the order id from the path.

Build the app the way ``create_app`` in ``api_endpoint_complete_router.py`` does,
with this file's ``domain`` and ``router``.

Usage, once the app is running:
    # POST to create an order first
    curl -X POST http://localhost:8000/orders \\
        -H "Content-Type: application/json" \\
        -d '{"order_id": "ORD-001", "customer_id": "CUST-123", "total_amount": 99.99}'

    # PUT to cancel the order using path parameter
    curl -X PUT http://localhost:8000/orders/ORD-001/cancel \\
        -H "Content-Type: application/json" \\
        -d '{"reason": "Customer changed mind"}'
"""

from datetime import UTC, datetime
from decimal import Decimal as D

from fastapi import APIRouter

from protean import Domain, current_domain, handle
from protean.exceptions import InvalidStateError
from protean.fields import DateTime, Decimal, Identifier, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer's order, which can be placed and cancelled."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4)
    status: String(default="draft")
    placed_at: DateTime()
    cancelled_at: DateTime()
    cancel_reason: String()

    def place(self, total_amount: D):
        self.total_amount = total_amount
        self.status = "placed"
        self.placed_at = datetime.now(UTC)

    def cancel(self, reason: str):
        if self.status not in ("draft", "placed"):
            raise InvalidStateError(f"Cannot cancel order in '{self.status}' status")
        self.status = "cancelled"
        self.cancelled_at = datetime.now(UTC)
        self.cancel_reason = reason


@domain.command(part_of="Order")
class PlaceOrder:
    """A request to place a new order."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Order")
class CancelOrder:
    """A request to cancel an existing order."""

    order_id: Identifier(required=True)
    reason: String(required=True)


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(CancelOrder)
    def handle_cancel_order(self, command: CancelOrder):
        order = current_domain.repository_for(Order).get(command.order_id)
        order.cancel(reason=command.reason)
        current_domain.repository_for(Order).add(order)
        return order.order_id


router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", status_code=201)
def create_order(payload: dict):
    """Create a new order."""
    command = PlaceOrder(
        order_id=payload.get("order_id"),
        customer_id=payload.get("customer_id"),
        total_amount=payload.get("total_amount"),
    )
    result = current_domain.process(command, asynchronous=False)
    return {"order_id": result, "status": "placed"}


@router.put("/{order_id}/cancel")
def cancel_order(order_id: str, payload: dict):
    """Cancel an existing order."""
    command = CancelOrder(order_id=order_id, reason=payload.get("reason"))
    result = current_domain.process(command, asynchronous=False)
    return {"order_id": result, "status": "cancelled"}
