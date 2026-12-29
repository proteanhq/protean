---
name: add-command
description: Add a complete command flow to an existing aggregate. It creates a command class, a FastAPI API endpoint, and a command handler with repository logic. This is the primary workflow for adding write operations to a Protean domain. Use when the user wants to "add a command", "add an action", "add an operation", "expose a write endpoint", "create a command flow", "wire up a POST endpoint", "add a new operation to an aggregate", or describes an action like "I want users to be able to [verb] a [thing]" (e.g., "place an order", "register a user", "cancel a reservation"). This workflow composes the command, command-handler, and api-endpoint element skills.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework, fastapi
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [command, command-handler, api-endpoint]
---

# Add Command Flow

This workflow adds a complete command flow to an existing aggregate. It creates three artifacts that work together:

1. **Command**: An immutable DTO expressing intent (e.g., `PlaceOrder`)
2. **API Endpoint**: A thin FastAPI adapter that accepts HTTP payloads and submits commands
3. **Command Handler**: Orchestrates aggregate creation/loading, method invocation, and persistence

## What this creates

| Artifact | Role | File location |
|----------|------|---------------|
| Command class | Carries intent data | `<aggregate_folder>/<verb>_<noun>.py` |
| Command Handler | Loads/creates aggregate, calls methods, persists | Same file as command |
| API Endpoint | Translates HTTP to command, calls `domain.process()` | `<aggregate_folder>/<noun>_api.py` |

## Information to gather

Before generating, ensure you know the following. **If any item is unknown, ask the user before proceeding.**

- [ ] **Which aggregate** the command targets (must already exist)
- [ ] **Action name** (imperative verb + noun, e.g., PlaceOrder, CancelReservation)
- [ ] **Command fields** (the data needed to perform the action)
- [ ] **Create vs. Update**: Does this create a new aggregate or modify an existing one?
- [ ] **Aggregate method**: What method on the aggregate performs the business logic?
- [ ] **HTTP verb and route**: POST for creation, PUT for updates/actions

## Process

### Step 1: Define the Command

Follow the patterns in [command](../command/SKILL.md).

Key points for this workflow:
- Name with imperative verb: `PlaceOrder`, `RegisterUser`, `CancelReservation`
- Always specify `part_of="AggregateName"` (string, not class reference)
- Include all fields the handler needs (IDs, data fields)
- Commands are DTOs: only simple fields and value objects, no entities

```python
from decimal import Decimal


class PlaceOrder(Command, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)
```

### Step 2: Define the Command Handler

Follow the patterns in [command-handler](../command-handler/SKILL.md).

Key points for this workflow:
- Use `part_of=AggregateClass` when the class is in scope. A string reference also works and resolves at `init`
- Use `@handle(CommandClass)` decorator on handler methods
- **Creating aggregates**: Construct from command data, call method, persist with `domain.repository_for(Aggregate).add()`
- **Updating aggregates**: Load with `domain.repository_for(Aggregate).get(id)`, call method, persist with the same `add()`
- The aggregate method holds the business checks. The handler and the endpoint do not repeat them
- Return the aggregate's identifier for synchronous processing
- Each handler runs within an implicit UnitOfWork, so do not wrap it in one

The handler works on an existing `Order` aggregate like this one:

```python
from decimal import Decimal


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="draft")
    cancellation_reason: str | None = field(max_length=200, default=None)

    def place(self, total_amount: Decimal):
        self.total_amount = total_amount
        self.status = "placed"

    def cancel(self, reason: str):
        self.status = "cancelled"
        self.cancellation_reason = reason
```

```python
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)
        domain.repository_for(Order).add(order)
        return order.order_id
```

## Adding to an existing handler

When the aggregate already has a command handler, add the new `@handle` method to the existing handler class; do not create a second handler. Protean enforces one handler per command but allows multiple `@handle` methods in one handler class. Every command in a handler is `part_of` the handler's aggregate, and Protean raises `IncorrectUsageError` for a command of another aggregate.

```python
# In place_order.py - add new command and handler method
class CancelOrder(Command, part_of="Order"):
    order_id: str
    reason: str = field(max_length=200)

# Add to existing handler
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command): ...

    @handle(CancelOrder)
    def handle_cancel(self, command: CancelOrder):
        order = domain.repository_for(Order).get(command.order_id)
        order.cancel(reason=command.reason)
        domain.repository_for(Order).add(order)
```

### Step 3: Define the API Endpoint

Follow the patterns in [api-endpoint](../api-endpoint/SKILL.md).

Key points for this workflow:
- The endpoint is a thin adapter with no business logic
- Call `domain.init()` at app startup (the `lifespan` hook), after every registration and before the first request
- Always set up domain context middleware
- Construct command from request payload (and path parameters)
- Use `current_domain.process(command, asynchronous=False)` for synchronous processing
- Return appropriate HTTP status codes (201 for creation, 200 for updates)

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


@app.post("/orders", status_code=201)
async def create_order(request: Request):
    payload = await request.json()
    command = PlaceOrder(
        order_id=payload["order_id"],
        customer_id=payload["customer_id"],
        total_amount=payload["total_amount"],
    )
    result = current_domain.process(command, asynchronous=False)
    return JSONResponse(status_code=201, content={"order_id": result})
```

## File organization (Screaming Architecture)

Colocate command + handler in a single file named after the action. Place API endpoints in a separate `<aggregate>_api.py` file:

```
src/myapp/order/
├── order.py              # Aggregate + entities + VOs
├── place_order.py        # PlaceOrder command + OrderCommandHandler
├── cancel_order.py       # CancelOrder command (add to existing handler or new file)
└── order_api.py          # All API endpoints for Order
```

## Key rules

1. **Commands use `part_of="String"`**: Handlers usually pass the class, `part_of=ClassRef`, and a string works on a handler too
2. **One handler per command**: Protean enforces this; multiple `@handle` methods in one handler is fine
3. **Implicit UnitOfWork**: Do NOT wrap handler methods in manual UnitOfWork
4. **Endpoints are thin**: Only construct commands and call `domain.process()`. No repository access, no business logic
5. **Endpoints call `current_domain.process()`**: Never call a handler directly
6. **Domain context middleware is required**: Without it, `current_domain` is not available
7. **Return values**: Handler returns go back to the caller when using `asynchronous=False`

## Complete examples

- [Create-aggregate command flow](references/create-aggregate-flow.md): Full flow for creating a new aggregate (POST)
- [Update-aggregate command flow](references/update-aggregate-flow.md): Full flow for modifying an existing aggregate (PUT)
- [Multiple commands flow](references/multiple-commands-flow.md): Adding multiple commands to one aggregate

### Asset files
- [add_command_create_flow/domain.py](assets/add_command_create_flow/domain.py): Complete create-aggregate flow with endpoint
- [add_command_update_flow/domain.py](assets/add_command_update_flow/domain.py): Complete update-aggregate flow with endpoint
- [add_command_multiple_commands/domain.py](assets/add_command_multiple_commands/domain.py): Multiple commands with shared handler and router

## Related skills

- [command](../command/SKILL.md): Command definition, fields, and naming
- [command-handler](../command-handler/SKILL.md): Handling commands and orchestrating aggregates
- [api-endpoint](../api-endpoint/SKILL.md): Exposing commands over HTTP

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
