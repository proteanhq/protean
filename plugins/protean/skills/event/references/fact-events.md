# Fact Events

Fact events contain the complete state of an aggregate at a specific point in time. They enable the Event-carried State Transfer pattern, where consumers receive all necessary information without needing to track history or query for additional data.

The complete implementation is in [assets/event_fact/domain.py](../assets/event_fact/domain.py).

## Characteristics

### 1. Complete State

A fact event carries every field of the aggregate. You do not declare the event class. Set `fact_events=True` on the aggregate, and Protean generates an `<Aggregate>FactEvent` class from the aggregate's fields during `domain.init()`. For `Customer`, the class is `CustomerFactEvent`.

```python
from decimal import Decimal
from typing import Any

from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)

class Customer(Aggregate, fact_events=True):
    email: str = field(max_length=255)
    full_name: str = field(max_length=200)
    phone: str | None = field(max_length=20, default=None)
    primary_address: Address | None = None
    status: str = field(max_length=20, default="active")
    account_type: str = field(max_length=50, default="standard")
    loyalty_tier: str | None = field(max_length=50, default=None)
    preferences: dict[str, Any] = field(default_factory=dict)

    def upgrade(self, tier):
        self.account_type = "premium"
        self.loyalty_tier = tier
```

### 2. Self-contained Information

Consumers read the whole state from one event. The repository writes the fact event when it saves the aggregate. It goes to the `<stream_category>-fact-<id>` stream. The example below reads one back as a `CustomerFactEvent`.

### Customer Profile Updates

Every save that changes the customer adds one fact event. The last one holds the current state.

### When Fact Events Are Written

You never raise a fact event yourself. The repository writes one when it saves an aggregate that is new or has changed. Saving an unchanged aggregate writes no fact event, unless an earlier `add()` of the same object stored the aggregate's row and failed before it raised the fact event. On a state-stored aggregate, adding or removing a child entity counts as a change.

```python
domain.init()
with domain.domain_context():
    customer = Customer(
        email="john.doe@example.com",
        full_name="John Doe",
        primary_address=Address(
            street="456 Market St",
            city="San Francisco",
            postal_code="94102",
            country="USA",
        ),
    )
    domain.repository_for(Customer).add(customer)

    stream = f"{Customer.meta_.stream_category}-fact-{customer.id}"
    fact = domain.event_store.read_last_message(stream).to_domain_object()
    print(type(fact).__name__)  # CustomerFactEvent
    print(fact.full_name, fact.primary_address.city)  # John Doe San Francisco

    repo = domain.repository_for(Customer)
    customer = Customer(email="jane.roe@example.com", full_name="Jane Roe")
    repo.add(customer)

    customer = repo.get(customer.id)
    customer.upgrade("gold")
    repo.add(customer)

    stream = f"{Customer.meta_.stream_category}-fact-{customer.id}"
    messages = list(domain.event_store.read_all(stream))
    latest = messages[-1].to_domain_object()
    print(len(messages), type(latest).__name__)  # 2 CustomerFactEvent
    print(latest.account_type, latest.loyalty_tier)  # premium gold

    customer = Customer(email="sam.lee@example.com", full_name="Sam Lee")
    repo.add(customer)

    customer = repo.get(customer.id)
    repo.add(customer)  # no changes, so no new fact event

    stream = f"{Customer.meta_.stream_category}-fact-{customer.id}"
    print(len(list(domain.event_store.read_all(stream))))  # 1
```

## When to Use Fact Events

The table in [Delta Events](./delta-events.md#when-to-use-delta-events-vs-fact-events) compares the two kinds.

### Hybrid Approach

Many systems use both:
- **Delta events** for internal event sourcing and projections
- **Fact events** for external communication and integration

The aggregate raises delta events by hand and also turns on `fact_events=True`. Each save writes both:

```python
from datetime import datetime, timezone
from decimal import Decimal

domain = Domain()

class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)

# Internal delta events
class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime

class OrderShipped(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime

# External consumers read the generated OrderFactEvent
class Order(Aggregate, fact_events=True):
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
    total: Money | None = None
    shipping_address: Address | None = None
    placed_at: datetime | None = None
    shipped_at: datetime | None = None

    def place(self):
        self.status = "placed"
        self.placed_at = datetime.now(timezone.utc)
        self.raise_(OrderPlaced(
            order_id=self.id,
            customer_id=self.customer_id,
            placed_at=self.placed_at,
        ))

    def ship(self):
        self.status = "shipped"
        self.shipped_at = datetime.now(timezone.utc)
        self.raise_(OrderShipped(order_id=self.id, shipped_at=self.shipped_at))
```

## Examples

### E-Commerce Order

The delta events go to the order's own stream. The fact events go to the fact stream, one per save:

```python
domain.init()
with domain.domain_context():
    repo = domain.repository_for(Order)
    order = Order(customer_id="CUST-123", total=Money(amount=99.99))
    order.place()
    repo.add(order)  # writes OrderPlaced and the first OrderFactEvent

    order = repo.get(order.id)
    order.ship()
    repo.add(order)  # writes OrderShipped and a second OrderFactEvent

    store = domain.event_store
    category = Order.meta_.stream_category
    delta = [type(m.to_domain_object()).__name__ for m in store.read_all(f"{category}-{order.id}")]
    facts = [m.to_domain_object().status for m in store.read_all(f"{category}-fact-{order.id}")]
    print(delta)  # ['OrderPlaced', 'OrderShipped']
    print(facts)  # ['placed', 'shipped']
```

## Best Practices

1. **Version carefully**: The event's fields follow the aggregate's fields, so changing the aggregate changes what every consumer receives
2. **Read the timestamp from metadata**: `fact._metadata.headers.time` records when the save happened

## Related

- [Delta Events](./delta-events.md): Incremental state changes
- [With Value Objects](./with-value-objects.md): Using value objects in events
- [Raising Events](./raising-events.md): How to emit events from aggregates
