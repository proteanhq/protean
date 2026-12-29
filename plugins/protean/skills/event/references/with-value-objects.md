# Events with Value Objects

An event can carry value objects for structured, immutable data such as `Money` or `Address`. The same value object classes serve the aggregate and its events.

The complete implementation is in [assets/event_with_value_object/domain.py](../assets/event_with_value_object/domain.py).

## Common Value Objects in Events

The events on this page belong to these aggregates. `Order` is defined in [Creating Events with Value Objects](#creating-events-with-value-objects).

```python
class User(Aggregate):
    email: str | None = field(max_length=254, default=None)
```

### Money

The most common value object in business events:

```python
from datetime import datetime
from decimal import Decimal

from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(amount=self.amount + other.amount, currency=self.currency)

class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money
    placed_at: datetime
```

### Address

For shipping, billing, and location information:

```python
class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)

class OrderShipped(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime
    shipping_address: Address
    tracking_number: str = field(max_length=50)
```

## Multiple Value Objects in One Event

Events can contain multiple value objects:

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)

    # Multiple value objects
    total: Money
    shipping_address: Address
    billing_address: Address | None = None

    placed_at: datetime
```

## Nested Value Objects

Value objects can contain other value objects:

```python
class PriceBreakdown(ValueObject):
    subtotal: Money
    tax: Money
    shipping: Money
    discount: Money | None = None

    @property
    def total(self) -> Money:
        result = Money(
            amount=self.subtotal.amount + self.tax.amount + self.shipping.amount,
            currency=self.subtotal.currency
        )
        if self.discount:
            result = Money(
                amount=result.amount - self.discount.amount,
                currency=result.currency
            )
        return result

class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    pricing: PriceBreakdown
    placed_at: datetime
```

## Value Objects vs Simple Fields

### When to Use Value Objects

Use value objects when:
- Multiple related attributes form a cohesive concept (Money has amount + currency)
- You need behavior/validation on the data (currency conversion, address validation)
- The concept is reused across multiple events/aggregates
- Type safety and domain clarity are important

### When to Use Simple Fields

Use simple fields when:
- Single primitive value is sufficient
- No related attributes or behavior needed
- Concept is specific to this one event

```python
# Good: Simple field for single value
class UserEmailChanged(Event, part_of="User"):
    user_id: str = field(identifier=True, max_length=36)
    new_email: str = field(max_length=254)  # Just a string
    changed_at: datetime

# Good: Value object for complex concept
class OrderPlaced(Event, part_of="Order"):
    order_id: str = field(identifier=True, max_length=36)
    total: Money  # Complex: amount + currency
    placed_at: datetime
```

## Creating Events with Value Objects

When raising events, instantiate value objects:

```python
from datetime import datetime, timezone


class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money
    shipping_address: Address
    placed_at: datetime

class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
    total: Money | None = None
    shipping_address: Address | None = None

    def place(self):
        self.status = "placed"

        # Raise event with value objects
        self.raise_(OrderPlaced(
            order_id=self.order_id,
            customer_id=self.customer_id,
            total=self.total,  # Value object from aggregate
            shipping_address=self.shipping_address,
            placed_at=datetime.now(timezone.utc)
        ))

# Usage
domain.init()

with domain.domain_context():
    order = Order(
        order_id="ORD-001",
        customer_id="CUST-123",
        total=Money(amount=99.99, currency="USD"),
        shipping_address=Address(
            street="123 Main St",
            city="San Francisco",
            state="CA",
            postal_code="94102",
            country="USA"
        )
    )
    order.place()
```

## Related

- [Delta Events](./delta-events.md): Incremental state changes
- [Fact Events](./fact-events.md): Complete state snapshots
- `value-object`: Detailed value object patterns
