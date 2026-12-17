"""Place an order through one POST endpoint on an APIRouter.

Build the app the way ``create_app`` in ``api_endpoint_complete_router/domain.py`` does,
with this file's ``domain`` and ``router``.

Usage, once the app is running:
    # POST /orders with JSON payload
    curl -X POST http://localhost:8000/orders \\
        -H "Content-Type: application/json" \\
        -d '{"order_id": "ORD-001", "customer_id": "CUST-123", "total_amount": 99.99}'
"""

from datetime import UTC, datetime
from decimal import Decimal as D

from fastapi import APIRouter

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import DateTime, Decimal, Identifier, String

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4)
    status: String(default="draft")
    placed_at: DateTime()

    def place(self, total_amount: D):
        self.total_amount = total_amount
        self.status = "placed"
        self.placed_at = datetime.now(UTC)


class PlaceOrder(Command, part_of="Order"):
    """A request to place a new order."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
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


domain.init()
