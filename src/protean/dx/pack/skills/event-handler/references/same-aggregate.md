# Same-Aggregate Event Handling

An event handler that belongs to the same aggregate whose events it processes. This is the simplest event handler pattern.

## Overview

When an event handler's `part_of` points to an aggregate and no `stream_category` is specified, the handler automatically listens to that aggregate's own event stream. Use this when the aggregate needs reactive side effects triggered by its own state changes.

Common use cases:
- Generating confirmation numbers or reference codes after an action
- Updating derived state within the same aggregate boundary
- Triggering internal workflows (e.g., scheduling follow-ups)

## Code

The complete implementation is in [assets/event_handler_same_aggregate/domain.py](../assets/event_handler_same_aggregate/domain.py).

## Walkthrough

### The Event

```python
from decimal import Decimal


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)
```

### The Aggregate

```python
class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="draft")
    confirmation_number: str | None = field(max_length=50, default=None)

    def place(self):
        self.status = "placed"
        self.raise_(OrderPlaced(...))
```

The aggregate raises the event inside its business method via `self.raise_()`.

### The Event Handler

```python
class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = domain.repository_for(Order)
        order = repo.get(event.order_id)
        order.confirmation_number = f"CONF-{event.order_id}"
        repo.add(order)
```

The handler loads the aggregate from the repository (it gets a fresh copy, not the same instance that raised the event), applies side effects, and persists.

## When NOT to Use

- If the handler updates a different aggregate, use a cross-aggregate handler instead
- If the logic is part of the core business rule, keep it in the aggregate method itself

## Related

- [Cross-Aggregate](./cross-aggregate.md): Handling events from another aggregate
- [Anti-patterns](./anti-patterns.md): Common mistakes
- `event`: Events are the input to event handlers
- `aggregate`: Event handlers are always connected to aggregates
