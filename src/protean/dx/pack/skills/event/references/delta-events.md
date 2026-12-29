# Delta Events

Delta events capture one incremental change to an aggregate's state: what changed, not the complete state. Most events are delta events.

The complete implementation is in [assets/event_simple/domain.py](../assets/event_simple/domain.py).

## Characteristics

The events on this page belong to this aggregate:

```python
class Order(Aggregate):
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
```

### Multiple Event Types per Aggregate

Aggregates typically emit multiple delta event types, each representing a different state transition:

```python
from datetime import datetime


class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime

class OrderShipped(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime
    tracking_number: str = field(max_length=50)

class OrderCancelled(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    cancelled_at: datetime
    reason: str = field(max_length=200)
```

## When to Use Delta Events vs Fact Events

| Scenario | Use Delta Events | Use Fact Events |
|----------|------------------|-----------------|
| Event Sourcing | ✓ (reconstruct state by replaying) | × (too heavy) |
| Internal projections | ✓ (custom read models) | Sometimes |
| External consumers | Sometimes | ✓ (don't want to track history) |
| Audit trail | ✓ (detailed change log) | × |
| Cross-context communication | Depends | ✓ (simpler for consumers) |

## Related

- [Fact Events](./fact-events.md): Complete state snapshots
- [Event Versioning](./event-versioning.md): Handling schema evolution
- [Raising Events](./raising-events.md): How to emit events from aggregates
