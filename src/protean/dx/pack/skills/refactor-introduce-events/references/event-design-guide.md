# Event Design Guide

How to design domain events when introducing event-driven coordination.

## Event Naming

Use past tense. Events describe what already happened:

| Action | Event name |
|--------|-----------|
| Place an order | `OrderPlaced` |
| Ship a package | `PackageShipped` |
| Cancel subscription | `SubscriptionCancelled` |
| Approve request | `RequestApproved` |

## What to Include in Events

### How much to include

- **Too thin**: Only the aggregate ID, which forces consumers to look up the source aggregate
- **Too fat**: The entire aggregate state, which couples consumers to the full schema
- **Just right**: The changed data plus context needed by known consumers

### Include

- **Identity**: The source aggregate's ID (always)
- **Changed data**: Fields that changed as part of this action
- **Context for consumers**: Data that known event handlers will need (avoids round-trips)

### Exclude

- **Internal state**: Implementation details of the source aggregate
- **Computed values**: Things consumers can derive from what you provide
- **Unrelated data**: Fields that didn't change and aren't needed by consumers

### Example

The event belongs to an `Order` aggregate:

```python
from decimal import Decimal


class Order(Aggregate):
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

An event that carries what its handlers need:

```python
# Good: includes what handlers need
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str = field(max_length=36)     # Notification handler needs this
    product_id: str = field(max_length=36)       # Inventory handler needs this
    quantity: int         # Inventory handler needs this
    total_amount: Decimal = field(precision=19, scale=4)  # Analytics might need this
```

Two shapes to avoid:

```python
# fragment
# Bad: too thin
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    # Every handler has to load the Order to get product_id, quantity, etc.

# Bad: too fat
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str | None = field(max_length=36, default=None)
    product_id: str | None = field(max_length=36, default=None)
    quantity: int | None = None
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str | None = field(max_length=20, default=None)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    _version: int | None = None
    # Not needed by known handlers
    shipping_address_street: str | None = field(max_length=100, default=None)
    # ... 15 more fields
```

## One Event per State Change

Each distinct business action gets its own event. Don't combine unrelated actions:

```python
# fragment
# Good: separate events
class OrderPlaced: ...
class OrderShipped: ...
class OrderCancelled: ...

# Bad: generic event with action type
class OrderUpdated:
    # "placed", "shipped", "cancelled"
    action: str | None = field(max_length=100, default=None)
    # Consumers must parse the action string
```

## Event Flow Topology

Design event flows as directed acyclic graphs (DAGs), never circular ones:

```
Order ─── OrderPlaced ──┬──> Inventory (reserve stock)
                        ├──> Notification (send confirmation)
                        └──> Analytics (track conversion)

Payment ── PaymentProcessed ──> Order (mark as paid)
```

If A's events trigger changes in B, and B's events trigger changes in A, you have a
circular dependency. Break it by introducing a process manager or rethinking boundaries.

## Related

- [anti-patterns.md](anti-patterns.md): Event introduction mistakes
