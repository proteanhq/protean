# Multiple Commands Flow

One `Order` aggregate takes three commands, `PlaceOrder`, `PayOrder` and `CancelOrder`. One `OrderCommandHandler` handles all three, mixing the create and update patterns, and one FastAPI app exposes them.

## Walkthrough

### The Aggregate

The commands below all act on one `Order` aggregate:

```python
from decimal import Decimal


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="draft")
    payment_method: str | None = field(max_length=50, default=None)
    cancel_reason: str | None = field(max_length=200, default=None)

    def place(self, total_amount: Decimal):
        self.total_amount = total_amount
        self.status = "placed"

    def pay(self, payment_method: str):
        if self.status != "placed":
            raise ValueError(f"Cannot pay for order in '{self.status}' status")
        self.payment_method = payment_method
        self.status = "paid"

    def cancel(self, reason: str):
        if self.status in ("paid", "cancelled"):
            raise ValueError(f"Cannot cancel order in '{self.status}' status")
        self.status = "cancelled"
        self.cancel_reason = reason
```

### Multiple Commands

```python
class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)

class PayOrder(Command, part_of="Order"):
    order_id: str
    payment_method: str = field(max_length=50)

class CancelOrder(Command, part_of="Order"):
    order_id: str
    reason: str = field(max_length=200)
```

### Shared Handler

```python
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        # CREATE pattern: construct + call method + persist
        ...

    @handle(PayOrder)
    def handle_pay_order(self, command: PayOrder):
        # UPDATE pattern: load + call method + persist
        ...

    @handle(CancelOrder)
    def handle_cancel_order(self, command: CancelOrder):
        # UPDATE pattern: load + call method + persist
        ...
```

Every command the handler handles must have the same `part_of` as the handler.

### Adding a New Command to an Existing Aggregate

When the aggregate already has commands and a handler, define the new command in the aggregate's module:

```python
class RefundOrder(Command, part_of="Order"):
    order_id: str
    refund_amount: Decimal = field(precision=19, scale=4)
```

Add a `@handle` method to the existing handler:

```python
@handle(RefundOrder)
def handle_refund(self, command: RefundOrder):
    order = domain.repository_for(Order).get(command.order_id)
    order.refund(amount=command.refund_amount)
    domain.repository_for(Order).add(order)
    return order.order_id
```

When the aggregate has no `refund` method yet, add it:

```python
def refund(self, amount: Decimal):
    if self.status != "paid":
        raise ValueError("Can only refund paid orders")
    self.status = "refunded"
```

### Router Pattern

Map each command to an appropriate HTTP verb and route:

| Command | HTTP | Route | Pattern |
|---------|------|-------|---------|
| `PlaceOrder` | POST | `/orders` | Create (body only) |
| `PayOrder` | PUT | `/orders/{id}/pay` | Update (path + body) |
| `CancelOrder` | PUT | `/orders/{id}/cancel` | Update (path + body) |
| `RefundOrder` | PUT | `/orders/{id}/refund` | Update (path + body) |

All endpoints live on one FastAPI app. The middleware gives each request a domain context, so `current_domain` works in the endpoints. The code below adds the `refund` endpoint to the same app, after the other three:

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import Aggregate, Command, CommandHandler, current_domain


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Wire the commands and handlers once, before the app takes requests
    domain.init()
    try:
        yield
    finally:
        # Release the adapter connections on shutdown, even after an error
        domain.close()


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def domain_context_middleware(request: Request, call_next):
    with domain.domain_context():
        return await call_next(request)


@app.put("/orders/{order_id}/refund")
async def refund_order(order_id: str, request: Request):
    payload = await request.json()
    command = RefundOrder(
        order_id=order_id,
        refund_amount=payload["refund_amount"],
    )
    result = current_domain.process(command, asynchronous=False)
    return JSONResponse(content={"order_id": result, "status": "refunded"})
```

## State Transitions

The Order example demonstrates a typical state machine:

```
draft → placed → paid → (terminal)
  ↓        ↓
cancelled  cancelled
```

Each transition is triggered by a command and enforced by the aggregate's business logic. The handler loads, calls and persists. It does not check states.

## Related

- [Create-aggregate flow](./create-aggregate-flow.md): Deep dive into the create pattern
- [Update-aggregate flow](./update-aggregate-flow.md): Deep dive into the update pattern
