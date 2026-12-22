# Handle Domain Errors

DDD CQRS ES

A domain exception starts at an aggregate invariant and ends as an API response. Here is how to raise one, how it propagates, and where to handle it along the way.

______________________________________________________________________

## Exception hierarchy

Protean provides domain-specific exceptions that propagate naturally through the application layers:

| Exception               | When to use                                   | Typical HTTP mapping           |
| ----------------------- | --------------------------------------------- | ------------------------------ |
| `ValidationError`       | Invariant violation, field validation failure | 400                            |
| `InvalidDataError`      | Data type or value mismatch                   | 400                            |
| `ObjectNotFoundError`   | Aggregate not found in persistence            | 404                            |
| `InvalidStateError`     | Operation invalid for current aggregate state | 409                            |
| `InvalidOperationError` | Business rule prevents the operation          | 422                            |
| `ExpectedVersionError`  | Optimistic concurrency conflict (ES)          | 409, mapped by the application |

______________________________________________________________________

## Raising errors in aggregates

### From invariants

Invariants raise `ValidationError` when business rules are violated. The error dict uses `"_entity"` as the key for aggregate-level errors:

```
from protean.exceptions import ValidationError


class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")
    status = String(default="draft")

    @invariant.post
    def must_have_items(self):
        if not self.items:
            raise ValidationError({"_entity": ["Order must contain at least one item"]})


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, default=1)
    price: Float(min_value=0.0, default=0.0)
```

### From domain methods

Use `InvalidStateError` or `InvalidOperationError` for explicit business logic checks:

```
from protean.exceptions import InvalidStateError


class Order(Aggregate):
    status = String(default="draft")

    def cancel(self):
        if self.status == "shipped":
            raise InvalidStateError("Cannot cancel a shipped order")
        self.status = "cancelled"
```

______________________________________________________________________

## Error propagation through layers

Protean exceptions propagate naturally, don't catch them in handlers or services unless you need to translate them:

```
Aggregate method
  └── raises ValidationError / InvalidStateError
        └── propagates through Command Handler
              └── propagates through domain.process()
                    └── propagates through API endpoint
                          └── mapped to HTTP response by exception handler
```

### In command handlers

Let exceptions propagate. Don't wrap them:

```
class PlaceOrder(Command, part_of=Order):
    customer_id: Identifier(required=True)
    items: List(content_type=Dict)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command):
        order = Order(
            customer_id=command.customer_id,
            items=command.items,  # ValidationError if empty
        )
        order.place()  # InvalidStateError if invalid transition
        current_domain.repository_for(Order).add(order)
```

### In application services

Same principle, let domain exceptions propagate to the caller:

```
class OrderService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id, items):
        order = Order(customer_id=customer_id, items=items)
        order.place()
        current_domain.repository_for(Order).add(order)
        return order.id
```

______________________________________________________________________

## Repository errors

| Method                   | Raises                | When                      |
| ------------------------ | --------------------- | ------------------------- |
| `repo.get(id)`           | `ObjectNotFoundError` | ID not found              |
| `repo.find_by(**kwargs)` | `ObjectNotFoundError` | No match found            |
| `repo.find_by(**kwargs)` | `TooManyObjectsError` | Multiple matches          |
| `repo.find(criteria)`    | *(never)*             | Returns empty `ResultSet` |
| `repo.exists(criteria)`  | *(never)*             | Returns `bool`            |

Use `repo.find()` or `repo.exists()` when absence is expected, and `repo.get()` when absence is an error:

```
from protean.exceptions import InvalidOperationError
from protean.utils.query import Q


def load_order(order_id):
    repo = current_domain.repository_for(Order)

    # Absence is an error: let it raise
    order = repo.get(order_id)  # ObjectNotFoundError → 404
    return order


def register_customer(email):
    repo = current_domain.repository_for(Customer)

    # Absence is expected: check gracefully
    if repo.exists(Q(email=email)):
        raise InvalidOperationError("Email already registered")
    repo.add(Customer(email=email))
```

______________________________________________________________________

## Unit of Work errors

Transaction failures during `UnitOfWork.commit()` raise these errors:

- **`ExpectedVersionError`**: Optimistic concurrency conflict in event-sourced aggregates. The client should retry with fresh state.
- **`TransactionError`**: Wraps the underlying database error, with one exception below. The original exception is available as `exc.__cause__`.
- **`IncorrectUsageError`**: An event-sourced aggregate's events would go to a store with its own connection while another database write ran in the same UoW. The commit raises it before it appends the aggregate's events.

An event-sourced aggregate's events can go to a store with its own connection: memory, Message DB, or SQL with its own `database_uri`. A failed database commit after that append raises no error. The UoW logs the failure as `uow.commit_failed` and finishes the commit. A failed synchronous event handler or deferred command after the append still raises `TransactionError`. The [Unit of Work guide](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/#a-stored-append-is-the-commands-success) explains why.

______________________________________________________________________

## Mapping to HTTP responses

Use `register_exception_handlers` to automatically map domain exceptions to HTTP status codes in FastAPI:

```
from fastapi import FastAPI

from protean.integrations.fastapi import register_exception_handlers

app = FastAPI()
register_exception_handlers(app)
```

| Exception               | HTTP Status | Response body                       |
| ----------------------- | ----------- | ----------------------------------- |
| `ValidationError`       | 400         | `{"error": {"field": ["message"]}}` |
| `InvalidDataError`      | 400         | `{"error": {"field": ["message"]}}` |
| `ValueError`            | 400         | `{"error": "message"}`              |
| `ObjectNotFoundError`   | 404         | `{"error": "message"}`              |
| `InvalidStateError`     | 409         | `{"error": "message"}`              |
| `InvalidOperationError` | 422         | `{"error": "message"}`              |

`register_exception_handlers` registers no handler for `ExpectedVersionError`, so FastAPI returns 500 for it. To return 409, the application registers its own handler for `ExpectedVersionError`.

When a domain context is active, the response body also carries a `correlation_id` that matches the `X-Correlation-ID` response header.

Your endpoints don't need try/except blocks:

```
@app.post("/orders", status_code=201)
async def place_order(payload: dict):
    # ValidationError → 400, ObjectNotFoundError → 404, etc.
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}
```

See [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md) for full setup.

______________________________________________________________________

## Testing error conditions

Use `pytest.raises`:

```
import pytest

from protean.exceptions import ValidationError


def test_order_requires_items():
    with pytest.raises(ValidationError) as exc:
        Order(customer_id="c1", items=[])
    assert "must contain at least one item" in str(exc.value)
```

______________________________________________________________________

See also

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): How to define business rules.
- [Classify Async Processing Errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md): Error handling in event handlers and projectors.
- [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md): Exception handler setup.
