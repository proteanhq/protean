---
description: Process manager patterns — lifecycle, correlation, state transitions, and completion rules
globs: "**/*.py"
---

# Process Manager Patterns

## Lifecycle Rules

Every `@handle` method on a process manager must specify `correlate`. At least one handler
must have `start=True`. Mark the terminating handler `end=True`. `self.mark_as_complete()`
also completes an instance, but `check` reports `PROCESS_MANAGER_UNCLOSED` for a process
manager with no `end=True` handler.

```python
class Order(Aggregate):
    status: str = field(max_length=20, default="NEW")

class OrderPlaced(Event, part_of=Order):
    order_id: str = field(max_length=36)

class PaymentProcessed(Event, part_of=Order):
    order_id: str = field(max_length=36)

class OrderShipped(Event, part_of=Order):
    order_id: str = field(max_length=36)

class OrderFulfillmentProcess(ProcessManager, aggregates=[Order]):
    order_id: str = field(identifier=True, max_length=36)
    status: str = field(max_length=20, default="STARTED")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event):
        self.status = "AWAITING_PAYMENT"

    @handle(PaymentProcessed, correlate="order_id")
    def on_payment(self, event):
        self.status = "PAID"

    @handle(OrderShipped, correlate="order_id", end=True)
    def on_shipped(self, event):
        self.status = "COMPLETED"
```

## Correlation Identity

`correlate="field"` means the PM instance identity is derived from `event.field`. Events
with the same field value update the same PM instance.

## Completed PMs Skip Events

Once a PM reaches `end=True` or calls `self.mark_as_complete()`, subsequent events with
the same correlation ID are silently skipped.

## State Assertions Only

Process managers track state via transitions. Assert `.status`, `.is_complete`, and
`.transition_count` — PMs coordinate, they don't own business logic.
