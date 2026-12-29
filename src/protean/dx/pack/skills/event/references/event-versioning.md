# Event Versioning

Event versioning lets an event's schema change while existing consumers keep working. Events stay in the event store for good, so a consumer can meet an old version and a new one side by side.

The complete implementation is in [assets/event_versioning/domain.py](../assets/event_versioning/domain.py).

## Basic Versioning

The examples on this page use these aggregates and value objects:

```python
from decimal import Decimal


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)


class Order(Aggregate):
    customer_id: str | None = field(max_length=36, default=None)


class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)


class User(Aggregate):
    email: str | None = field(max_length=254, default=None)
```

`__version__` defaults to `1`. Declare it from the start, so the version is visible in the class when the schema changes:

```python
from datetime import datetime


class OrderPlaced(Event, part_of="Order"):
    __version__ = 1  # Always version from the beginning

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime
```

## Version Evolution Strategies

### 1. Changes That Keep the Same Version

Protean numbers an event's Protobuf fields in sorted name order. An added
optional field whose name sorts after every existing field keeps the same
version. A field that sorts earlier moves the numbers of the fields after it,
and `protean ir diff` reports that as breaking (`field_number_changed`) until
you bump `__version__` and register an upcaster, which may return the payload
unchanged.

Some changes don't require a new version:

**Adding optional fields:**
```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime
    # New optional field - backward compatible
    # Old events won't have this, default is None
    shipping_notes: str | None = field(max_length=100, default=None)
```

**Adding default values:**
```python
class ProductCreated(Event, part_of="Product"):
    __version__ = 1

    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    # New field with default - backward compatible
    product_type: str = field(max_length=50, default="uncategorized")
```

### 2. Breaking Changes (New Version)

Breaking changes require incrementing the version:

**Adding required fields:**
```python
from protean.fields import field


# v1 - original
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)

# v2 - added required field
class OrderPlaced(Event, part_of="Order"):
    __version__ = 2

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money  # New required field
```

**Removing fields:**
```python
# v1 - original
class UserRegistered(Event, part_of="User"):
    __version__ = 1

    user_id: str = field(identifier=True, max_length=36)
    username: str = field(max_length=50)
    email: str = field(max_length=254)

# v2 - removed username field
class UserRegistered(Event, part_of="User"):
    __version__ = 2

    user_id: str = field(identifier=True, max_length=36)
    email: str = field(max_length=254)
    # username field removed
```

**Changing field types:**
```python
# v1 - original
class PriceChanged(Event, part_of="Product"):
    __version__ = 1

    product_id: str = field(identifier=True, max_length=36)
    new_price: Decimal = field(precision=19, scale=4)  # A plain amount

# v2 - changed to value object
class PriceChanged(Event, part_of="Product"):
    __version__ = 2

    product_id: str = field(identifier=True, max_length=36)
    new_price: Money  # Now a value object
```

## Version Migration Patterns

### Pattern 1: A New Event for a New Fact

When the change records a different business fact, add a new event type with its own name, starting at version 1:

```python
from typing import Any


# The existing event keeps its name and its version
class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)

# A different fact gets its own event
class OrderPriced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    total: Money
    items: list[Any] = field(default_factory=list)
```

Do not put a version number in a class name, such as `OrderPlacedV2`. The framework links the versions of an event by its type name, so no upcaster can turn a stored `OrderPlaced` into an `OrderPlacedV2`. When the fact stays the same and only its shape changes, keep the name, raise `__version__` and add an upcaster (Pattern 2).

### Pattern 2: Upcasting

Transform old event versions to new format when reading:

```python
from protean import Aggregate, Event, Upcaster, ValueObject


class OrderPlaced(Event, part_of="Order"):
    __version__ = 2

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["total"] = {"amount": 0.0, "currency": "USD"}  # v1 had no total
        return data
```

`event_type` is the current event class. The framework applies the upcaster when it reads a stored v1 event. See the `upcaster` skill for chains, rules and testing.

### Pattern 3: Weak Schema

Use flexible fields for evolving data:

```python
from typing import Any


class OrderPlaced(Event, part_of="Order"):
    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)

    # Flexible metadata field for evolution
    # Can add new data without schema changes
    metadata: dict[str, Any] = field(default_factory=dict)
```

## Versioning Best Practices

### 1. Document Version Changes

```python
from typing import Any


class OrderPlaced(Event, part_of="Order"):
    """Order placement event.

    Version History:
    - v1: Initial version with basic order info
    - v2: Added total and items fields (2024-02-09)
    - v3: Changed price to Money value object (2024-03-15)
    """
    __version__ = 3

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money
    items: list[Any] = field(default_factory=list)
```

### 2. Test Multiple Versions

The version is not a payload field. It comes from the class attribute, and the event carries it in its metadata. Passing `__version__` as a keyword raises `ValidationError: {'__version__': ['Extra inputs are not permitted']}`.

Test that the current version builds and that the upcaster turns an old payload into a valid current one:

```python
from decimal import Decimal


class OrderPlaced(Event, part_of="Order"):
    __version__ = 2

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    total: Money


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["total"] = {"amount": 0.0, "currency": "USD"}
        return data


def test_v2_event_carries_its_version():
    event = OrderPlaced(
        order_id="ORD-001",
        customer_id="CUST-123",
        total=Money(amount=99.99, currency="USD"),
    )
    assert event.total.amount == Decimal("99.99")
    assert event._metadata.domain.version == 2
    assert event._metadata.headers.type.endswith(".v2")


def test_v1_payload_upcasts_to_v2():
    v1_data = {"order_id": "ORD-001", "customer_id": "CUST-123"}
    data = UpcastOrderPlacedV1ToV2().upcast(v1_data)
    event = OrderPlaced.from_dict(data)
    assert event.total.amount == Decimal("0.00")


domain.init()
with domain.domain_context():
    test_v2_event_carries_its_version()
    test_v1_payload_upcasts_to_v2()
```

## Common Versioning Scenarios

### Scenario 1: Splitting into Multiple Events

```python
domain = Domain()

class Order(Aggregate):
    customer_id: str | None = field(max_length=36, default=None)

class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)

# v1 - monolithic event
class OrderUpdated(Event, part_of="Order"):
    __version__ = 1
    order_id: str = field(identifier=True, max_length=36)
    update_type: str = field(max_length=50)  # "status", "address", "payment"
    new_value: str | None = field(max_length=100, default=None)

# v2 - split into focused events
class OrderStatusChanged(Event, part_of="Order"):
    __version__ = 1
    order_id: str = field(identifier=True, max_length=36)
    new_status: str = field(max_length=20)

class OrderAddressChanged(Event, part_of="Order"):
    __version__ = 1
    order_id: str = field(identifier=True, max_length=36)
    new_address: Address
```

## Related

- [Delta Events](./delta-events.md): Incremental state changes
- [Fact Events](./fact-events.md): Complete state snapshots
- [Anti-patterns](./anti-patterns.md): Common versioning mistakes
