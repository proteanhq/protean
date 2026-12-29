# Event Anti-Patterns

The examples share this setup. It defines the aggregates the events belong to and the `Money` value object:

```python
from datetime import datetime, timezone
from decimal import Decimal


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
    total: Money | None = None

class Payment(Aggregate):
    payment_id: str = field(identifier=True, max_length=36)

class Product(Aggregate):
    product_id: str = field(identifier=True, max_length=36)
```

## 1. Using Imperative Verbs Instead of Past-Tense

### ❌ Wrong

```python
class PlaceOrder(
    Event,
    part_of="Order",
):  # Imperative verb - this is a COMMAND, not an event!
    order_id: str = field(max_length=36)
```

```python
class ProcessPayment(Event, part_of="Payment"):  # Wrong - sounds like an instruction
    payment_id: str = field(max_length=36)
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):  # Past-tense - describes what happened
    order_id: str = field(identifier=True, max_length=36)
```

```python
class PaymentProcessed(Event, part_of="Payment"):  # Past-tense - this already occurred
    payment_id: str = field(identifier=True, max_length=36)
```

**Why it matters:** Events represent facts that have occurred, not instructions to be executed. Imperative names suggest commands, which are conceptually different from events.

## 2. Not Associating Events with Aggregates

### ❌ Wrong

```python
# fragment
class OrderPlaced(Event):
    order_id: str = field(max_length=36)
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
```

**Why it matters:** Protean writes an event to its aggregate's stream. An event class with neither `part_of` nor `stream_category` passes its class statement, and `domain.init()` raises `IncorrectUsageError`: ``Event `OrderPlaced` needs to be associated with an aggregate or a stream``.

## 3. Including Entities in Events

### ❌ Wrong

```python
# fragment
class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int

class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(max_length=36)
    items: list[LineItem] = field(default_factory=list)  # Wrong! Can't include entities
```

### ✅ Correct

```python
from typing import Any


class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    # Serialize entity data as dictionaries or simple values
    items: list[Any] = field(default_factory=list)
    # Or use value objects instead of entities
```

**Why it matters:** Events are DTOs (Data Transfer Objects). They can only contain simple fields and value objects, not entities or aggregates. Entities have identity and a lifecycle, and events are immutable facts.

## 4. Not Versioning Events

### ❌ Wrong

```python
class OrderPlaced(Event, part_of="Order"):
    # Missing __version__ attribute
    order_id: str = field(max_length=36)
    customer_id: str = field(max_length=36)
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1  # Always include version from the start

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
```

**Why it matters:** `__version__` defaults to `1`, so both classes produce the event type `OrderPlaced.v1`. Writing it out keeps the version visible in the class for the day you add v2 and its upcaster.

## 5. Raising Events Before State Changes

### ❌ Wrong

```python
class Order(Aggregate):
    status: str = field(max_length=20, default="draft")

    def place(self):
        # Wrong: Raising event before state change
        self.raise_(OrderPlaced(
            order_id=self.order_id,
            customer_id=self.customer_id
        ))

        self.status = "placed"  # State change after event
```

### ✅ Correct

```python
class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")

    def place(self):
        # Change state first
        self.status = "placed"

        # Then raise event
        self.raise_(OrderPlaced(
            order_id=self.order_id,
            customer_id=self.customer_id,
            placed_at=datetime.now(timezone.utc)
        ))
```

**Why it matters:** Events describe what happened. The state change must occur first, then the event records that it happened.

This rule is for aggregates that store their state. An event-sourced aggregate works the other way. The business method raises the event, and an `@apply` method changes the state. See the `event-sourced-aggregate` skill.

## 6. Raising Events for Failed Operations

### ❌ Wrong

```python
class Order(Aggregate):
    def place(self):
        if self.status != "draft":
            # Wrong: Raising event for failure
            self.raise_(OrderPlacementFailed(
                order_id=self.order_id,
                reason="Order already placed"
            ))
            raise ValueError("Order already placed")

        self.status = "placed"
        self.raise_(OrderPlaced(...))
```

### ✅ Correct

```python
class Order(Aggregate):
    def place(self):
        if self.status != "draft":
            # Just raise exception - no event for failures
            raise ValueError("Order already placed")

        self.status = "placed"
        # Only raise event on success
        self.raise_(OrderPlaced(
            order_id=self.order_id,
            customer_id=self.customer_id,
            placed_at=datetime.now(timezone.utc)
        ))
```

**Why it matters:** Events represent successful state changes. Validation failures and errors prevent the state change, so they produce no event.

## 7. Using Events for Queries

### ❌ Wrong

```python
class Order(Aggregate):
    def get_total(self):
        # Wrong: Raising event in query method
        self.raise_(OrderTotalQueried(order_id=self.order_id))
        return self.total
```

### ✅ Correct

```python
class Order(Aggregate):
    def get_total(self):
        # Query methods don't raise events - no state change
        return self.total
```

**Why it matters:** Events indicate state changes. Query operations that only read data should not raise events.

## 8. Forgetting Identifiers

### ❌ Wrong

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    # Missing identifier=True on order_id
    order_id: str = field(max_length=36)
    customer_id: str = field(max_length=36)
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)  # Mark as identifier
    customer_id: str = field(max_length=36)
```

**Why it matters:** The primary identifier field should be marked with `identifier=True` to indicate which field uniquely identifies the aggregate instance this event relates to.

## 9. Missing Timestamps

### ❌ Wrong

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    # Missing timestamp!
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime  # When did this happen?
```

**Why it matters:** Protean stamps every event with the time it was raised, in `_metadata.headers.time`. Add a field such as `placed_at` when consumers need the time of the business change in the payload.

## 10. Generic Event Names

### ❌ Wrong

```python
class OrderUpdated(Event, part_of="Order"):  # Too generic - what was updated?
    order_id: str = field(max_length=36)
    field_name: str | None = field(max_length=100, default=None)
    new_value: str | None = field(max_length=100, default=None)
```

```python
class StateChanged(Event, part_of="Product"):  # What state? How did it change?
    product_id: str = field(max_length=36)
    new_state: str | None = field(max_length=100, default=None)
```

### ✅ Correct

```python
class OrderShipped(Event, part_of="Order"):  # Specific - we know exactly what happened
    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime
    tracking_number: str = field(max_length=50)

class OrderCancelled(Event, part_of="Order"):  # Specific state transition
    order_id: str = field(identifier=True, max_length=36)
    cancelled_at: datetime
    reason: str = field(max_length=200)
```

**Why it matters:** Event names should clearly communicate what happened. Specific names make the domain model explicit and events self-documenting.

## 11. Forgetting Required Fields

### ❌ Wrong

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str | None = field(max_length=36, default=None)  # Should be required!
    customer_id: str | None = field(max_length=36, default=None)  # Should be required!
```

### ✅ Correct

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime
```

**Why it matters:** Critical event fields should be marked as required. Events should always have complete, valid data.

## Related

- [Delta Events](./delta-events.md): Proper event structure
- [Raising Events](./raising-events.md): Correct event emission patterns
- [Event Versioning](./event-versioning.md): Version management
