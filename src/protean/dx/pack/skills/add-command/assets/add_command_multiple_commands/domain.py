"""Place, pay for and cancel an Order through one command handler and three endpoints.

Usage:
    # Place an order
    curl -X POST http://localhost:8000/orders \\
        -H "Content-Type: application/json" \\
        -d '{"order_id": "ORD-001", "customer_id": "CUST-1", "total_amount": 99.99}'

    # Pay for the order
    curl -X PUT http://localhost:8000/orders/ORD-001/pay \\
        -H "Content-Type: application/json" \\
        -d '{"payment_method": "credit_card"}'

    # Cancel the order
    curl -X PUT http://localhost:8000/orders/ORD-001/cancel \\
        -H "Content-Type: application/json" \\
        -d '{"reason": "Changed my mind"}'
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain()


class Order(Aggregate):
    """A customer's purchase."""

    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="draft")
    payment_method: str | None = field(max_length=50, default=None)
    placed_at: datetime | None = None
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancel_reason: str | None = field(max_length=200, default=None)

    def place(self, total_amount: Decimal):
        self.total_amount = total_amount
        self.status = "placed"
        self.placed_at = datetime.now(UTC)

    def pay(self, payment_method: str):
        if self.status != "placed":
            raise ValueError(f"Cannot pay for order in '{self.status}' status")
        self.payment_method = payment_method
        self.status = "paid"
        self.paid_at = datetime.now(UTC)

    def cancel(self, reason: str):
        if self.status in ("paid", "cancelled"):
            raise ValueError(f"Cannot cancel order in '{self.status}' status")
        self.status = "cancelled"
        self.cancel_reason = reason
        self.cancelled_at = datetime.now(UTC)


class PlaceOrder(Command, part_of="Order"):
    """A request to place a new order."""

    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)


class PayOrder(Command, part_of="Order"):
    """A request to record the payment for an order."""

    order_id: str
    payment_method: str = field(max_length=50)


class CancelOrder(Command, part_of="Order"):
    """A request to cancel an order."""

    order_id: str
    reason: str = field(max_length=200)


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)
        domain.repository_for(Order).add(order)
        return order.order_id

    @handle(PayOrder)
    def handle_pay_order(self, command: PayOrder):
        order = domain.repository_for(Order).get(command.order_id)
        order.pay(payment_method=command.payment_method)
        domain.repository_for(Order).add(order)
        return order.order_id

    @handle(CancelOrder)
    def handle_cancel_order(self, command: CancelOrder):
        order = domain.repository_for(Order).get(command.order_id)
        order.cancel(reason=command.reason)
        domain.repository_for(Order).add(order)
        return order.order_id


app = FastAPI(title="Order API")


@app.middleware("http")
async def domain_context_middleware(request: Request, call_next):
    """Open a domain context so that endpoints can use `current_domain`."""
    with domain.domain_context():
        response = await call_next(request)
    return response


@app.post("/orders", status_code=201)
async def place_order(request: Request):
    """Place a new order."""
    payload = await request.json()

    command = PlaceOrder(
        order_id=payload["order_id"],
        customer_id=payload["customer_id"],
        total_amount=payload["total_amount"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        status_code=201,
        content={"order_id": result, "status": "placed"},
    )


@app.put("/orders/{order_id}/pay")
async def pay_order(order_id: str, request: Request):
    """Record the payment for an order."""
    payload = await request.json()

    command = PayOrder(
        order_id=order_id,
        payment_method=payload["payment_method"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        content={"order_id": result, "status": "paid"},
    )


@app.put("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, request: Request):
    """Cancel an order."""
    payload = await request.json()

    command = CancelOrder(
        order_id=order_id,
        reason=payload["reason"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        content={"order_id": result, "status": "cancelled"},
    )


domain.init()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
