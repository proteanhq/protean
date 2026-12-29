---
name: upcaster
description: "Define a Protean event upcaster: a class that transforms old event payloads to match the current schema version, enabling event schema evolution without breaking stored events. An upcaster subclasses Upcaster with the class keywords event_type=EventClass, from_version=1 and to_version=2, and implements an upcast(data) method. The framework automatically chains individual upcasters and applies them lazily during deserialization. Use when the user asks to 'create an upcaster', 'handle event schema migration', 'evolve an event schema', 'add a field to an existing event', 'rename a field in an event', 'migrate old events', 'transform stored events', 'handle event versioning', or when they need to change an event's schema while keeping old stored events compatible."
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - UPCASTER_GAP
---

# Upcaster

## Basic structure

An upcaster transforms old event payloads to the current schema during deserialization. Define one by subclassing `Upcaster` and implementing `upcast()`:

```python
from decimal import Decimal

from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.fields import field

domain = Domain()

class OrderPlaced(Event, part_of="Order"):
    __version__ = 2
    order_id: str
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)

class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data
```

## Key rules

1. **Subclass `Upcaster`**: Import it from `protean`
2. **Pass `event_type`, `from_version` and `to_version` as class keywords**: `class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2)`. All three options are required
3. **Implement `upcast(self, data: dict) -> dict`**: Receives the raw event payload dict, returns the transformed dict
4. **`event_type` is always the CURRENT event class**: Not the old version. The upcaster knows which event it targets by its current definition
5. **Bump `__version__` on the event class**: Set `__version__ = 2` on the event when you add an upcaster targeting v2. Default version is `1`
6. **One upcaster per version step**: Write v1→v2 and v2→v3 separately. Never skip versions that existed in production
7. **Keep upcasters pure**: No I/O, no database queries, no external API calls. Upcasting runs on the deserialization path for old-version events and must be fast
8. **Chains build automatically**: Register individual steps; the framework chains them into v1→v2→v3 during `domain.init()`
9. **Chain registration is validated at startup**: `domain.init()` detects duplicates, cycles, non-convergent chains, and missing event classes. It accepts a chain that reaches the current version but leaves out an older one, and an event with no upcasters. A stored payload at an uncovered version raises `DeserializationError` at read time. `check` reports that gap as `UPCASTER_GAP`
10. **Works everywhere transparently**: Event-sourced aggregate reconstruction (`@apply`), event handlers (`@handle`), and projectors all receive upcast events
11. **Lazy, zero-overhead for current events**: Current-version events take a fast path (direct type-string lookup). The upcaster chain is only consulted for old-version type strings

## Common transformations

Basic structure shows adding a required field with a default value.

### Renaming a field

```python
class UpcastV2ToV3(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data
```

### Removing an obsolete field

```python
class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data.pop("legacy_code", None)
        return data
```

### Computing a derived field

```python
class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data["line_item_count"] = len(data.get("items", []))
        return data
```

### Restructuring data (flat → nested)

This example evolves a `CustomerRegistered` event whose v2 stores the address as one nested value:

```python
from typing import Any


class CustomerRegistered(Event, part_of="Customer"):
    __version__ = 2
    customer_id: str
    address: dict[str, Any] = field(default_factory=dict)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
```

```python
class UpcastCustomerRegisteredV1ToV2(
    Upcaster,
    event_type=CustomerRegistered,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["address"] = {
            "street": data.pop("street", ""),
            "city": data.pop("city", ""),
            "zip_code": data.pop("zip_code", ""),
        }
        return data
```

## Multi-step chains

When an event evolves through multiple versions, register one upcaster per step. The framework chains them automatically:

```python
class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: str
    total_amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)

# v1 → v2: add currency
class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data

# v2 → v3: rename amount → total_amount
class UpcastV2ToV3(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data
```

A stored v1 event passes through both: v1→v2→v3. A stored v2 event passes through only v2→v3. A v3 event skips upcasting entirely.

## With event-sourced aggregates

Upcasting is especially valuable for ES aggregates because every reconstruction replays all events. With upcasters, `@apply` handlers only handle the current schema:

```python
class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    currency: str | None = field(max_length=3, default=None)

    @apply
    def on_placed(self, event: OrderPlaced):
        # Always receives current v3 schema: upcasters handle old versions
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
```

## With event handlers and projectors

Upcasting also applies to asynchronous event processing. Old events are upcast before reaching `@handle`. The handler below belongs to the `Order` aggregate, whose stream carries `OrderPlaced`, and records revenue through a helper:

```python
def record_revenue(amount, currency):
    print(f"Revenue: {amount} {currency}")
```

```python
class OrderRevenueHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Always receives current schema, even for historical replays
        record_revenue(event.total_amount, event.currency)
```

## Common mistakes

### Skipping versions in chains

```python
# fragment
# WRONG: if v2 existed in production, you need v1→v2 AND v2→v3
class SkipV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=3): ...
```

Instead: register one upcaster per step, as in [Multi-step chains](#multi-step-chains). A stored version with no upcaster path is what `check` reports as `UPCASTER_GAP` (Key rule 9).

### Performing I/O in upcast()

```python
# fragment
# WRONG: upcasting runs on the deserialization path and must stay fast
class SlowUpcaster(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        customer = db.query(Customer, data["customer_id"])  # NO! No I/O
        data["currency"] = customer.currency
        return data
```

Instead: transform the dict only, with defaults for values the old payload lacks.

### Pointing event_type at old class

```python
# fragment
# WRONG: event_type must be the CURRENT event class
class UpcastV1ToV2(Upcaster, event_type=OrderPlacedV1, from_version=1, to_version=2): ...
```

Instead: point `event_type` at the current class (Key rule 4).

### Forgetting to bump __version__

```python
# fragment
# WRONG: event still at default v1, but upcaster targets v2
class OrderShipped(Event, part_of="Order"):
    # __version__ not set: defaults to `1`
    order_id: str
    carrier: str = field(max_length=50)

class UpcastOrderShippedV1ToV2(
    Upcaster,
    event_type=OrderShipped,
    from_version=1,
    to_version=2,
): ...
```

Instead: set `__version__` on the event to the chain's final version, here `__version__ = 2`.

See [Anti-patterns](references/anti-patterns.md) for more.

## Detailed references

### Core Concepts
- [Upcaster Chain](references/upcaster-chain.md): How chain building, validation, and runtime application work
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them
- [When to Upcast](references/when-to-upcast.md): Decision guide: upcasting vs. new event type vs. no action

### Complete Examples
- [Basic Upcasters](assets/upcaster_basic/domain.py): Add field, rename field, remove field, compute derived field
- [Multi-Step Chain](assets/upcaster_multi_step_chain/domain.py): Event evolving through 4 versions with automatic chaining
- [With ES Aggregate](assets/upcaster_with_es_aggregate/domain.py): Clean @apply handlers with transparent upcasting
- [With Event Handler](assets/upcaster_with_event_handler/domain.py): Event handler and projector receiving upcast events

### Related Skills
- `event`: Event definition, `__version__`, naming conventions
- `event-sourced-aggregate`: `@apply` decorator, `from_events()`, ES repository
- `event-handler`: `@handle` decorator, event handler structure
- `projector`: `@handle`/`@on` decorator, projector structure

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
