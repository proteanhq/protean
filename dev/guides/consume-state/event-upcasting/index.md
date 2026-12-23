# Event Upcasting

## The Problem

In an event-sourced system, the event store is the source of truth. Events are immutable facts stored forever. But the domain model evolves: fields get renamed, new required fields are added, semantics change. When the system replays old events to reconstruct an aggregate, those events must match the current event class definition, or deserialization fails.

Without upcasting, developers face two unsatisfying choices:

1. **Scatter version-handling logic across `@apply` handlers** using `getattr` with defaults, duplicating defensive code everywhere.
1. **Maintain separate event classes for every version** (`OrderPlacedV1`, `OrderPlacedV2`, `OrderPlacedV3`), each with its own `@apply` handler, creating a growing maintenance burden.

Upcasting solves this by transforming old event payloads to the current schema **before** they reach any handler. Handlers always see the latest version.

______________________________________________________________________

## How It Works

Protean's upcasting works at the `Message` level, between raw event store storage and typed event construction:

```
Event Store → raw dict → Message.deserialize()
                            ↓
                   Message.to_domain_object()
                            ↓
                   ┌─ type string lookup ─┐
                   │  "Domain.Event.v1"   │
                   │  ↓ not found         │
                   │  check upcaster chain│
                   │  ↓ found             │
                   │  apply v1→v2→v3      │
                   │  ↓                   │
                   │  construct current   │
                   │  event class         │
                   └──────────────────────┘
                            ↓
                   typed Event object (current schema)
                            ↓
                   @apply / @handle / projector
```

**Key properties:**

- **Lazy**: Upcasting happens on read, not as a batch migration.
- **Zero overhead for current events**: The fast path (direct type-string lookup) is tried first. Upcasting only activates when the stored version doesn't match the current version.
- **Automatic chaining**: Register individual steps (v1→v2, v2→v3) and the framework chains them into v1→v2→v3 automatically.
- **Validated at startup**: `domain.init()` raises a `ConfigurationError` when a chain has a duplicate or a cycle, or does not converge to the current event version. A [version gap](#version-gaps-protean-check) passes `domain.init()`, and `protean check` reports it.

______________________________________________________________________

## Defining Upcasters

An upcaster is a class that subclasses `Upcaster` and implements a single method: `upcast(self, data: dict) -> dict`.

```
from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    amount = Float(required=True)
    currency = String(required=True)




class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        # All orders before v2 were in USD
        data["currency"] = "USD"
        return data
```

### Class Keywords

The [`Upcaster`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#upcaster) reference lists each class keyword it accepts. [Validation at Startup](#validation-at-startup) covers the errors a set of upcasters raises when its versions do not form one chain.

### The `upcast` Method

- Receives the raw event payload as a Python `dict`.
- Must return the transformed `dict`.
- Operates on raw data **before** the typed event object is constructed, so field types are their serialized form (strings, numbers, lists, dicts).
- Should be **fast and side-effect-free**, no database queries, no I/O. Upcasting runs on every deserialization.
- May mutate the input dict in place or return a new dict.

______________________________________________________________________

## Real-World Scenarios

### Scenario 1: Adding a New Required Field

Your `OrderPlaced` event originally had no `currency` field. Now you need to track currency, and it's required for correct calculations.

**Before (v1):**

```
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    amount = Float(required=True)
```

**After (v2):**

```
class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id = Identifier(required=True)
    amount = Float(required=True)
    currency = String(required=True)
```

**Upcaster:**

```
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        # All orders before v2 were in USD
        data["currency"] = "USD"
        return data
```

### Scenario 2: Splitting a Field

The field `customer_name` was split into `first_name` and `last_name`. A plain rename needs no upcaster: declare the new field with [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from).

**Current event and upcaster:**

```
from protean import Aggregate, Domain, Event, Upcaster, ValueObject
from protean.fields import Identifier, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Customers")


class Address(ValueObject):
    street = String()
    city = String()
    state = String()
    zip_code = String()


class Customer(Aggregate):
    customer_id = Identifier(identifier=True)


class CustomerRegistered(Event, part_of=Customer):
    __version__ = 3
    customer_id = Identifier(required=True)
    first_name = String(required=True)
    last_name = String()
    address = ValueObjectField(Address)



class UpcastCustomerRegisteredV1ToV2(
    Upcaster,
    event_type=CustomerRegistered,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        full_name = data.pop("customer_name")
        parts = full_name.split(" ", 1)
        data["first_name"] = parts[0]
        data["last_name"] = parts[1] if len(parts) > 1 else ""
        return data
```

`split(" ", 1)` splits on the first space only, so "Mary Ann Evans" becomes `first_name="Mary"` and `last_name="Ann Evans"`. Every v1 event stored a `customer_name`, so the upcaster reads it without a default. A stored event that lacks it fails to load with a `DeserializationError` that names `customer_name`.

### Scenario 3: Changing Data Structure

An address was stored as flat fields and is now a nested dict (to match a new `Address` value object).

**Upcaster:**

```
class UpcastCustomerRegisteredV2ToV3(
    Upcaster,
    event_type=CustomerRegistered,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["address"] = {
            "street": data.pop("street", ""),
            "city": data.pop("city", ""),
            "state": data.pop("state", ""),
            "zip_code": data.pop("zip_code", ""),
        }
        return data
```

### Scenario 4: Multi-Step Chain

When events evolve through multiple versions, each step gets its own upcaster. The framework chains them automatically.

```
from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.core.aggregate import apply
from protean.fields import Float, Identifier, String
from protean.utils.mixins import handle

domain = Domain(name="Ordering")


# v1: original schema
# v2: added currency
# v3: renamed amount → total_amount


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id = Identifier(required=True)
    total_amount = Float(required=True)
    currency = String(required=True)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data
```

A stored v1 event automatically passes through both upcasters: v1→v2→v3. A stored v2 event passes through only v2→v3. A stored v3 event skips upcasting entirely (zero overhead). The v2→v3 step reads `amount` without a default, so a stored event that lacks it fails to load with a `DeserializationError` that names `amount`.

The `amount → total_amount` step renames a field inside a version bump to show how the chain composes. A rename on its own uses `renamed_from` and needs no version bump, unless the new name sorts to a different position and so moves a Protobuf field number. The decision table below shows which change calls for which tool.

### Scenario 5: Removing an Obsolete Field

The `legacy_code` field was never used by any handler but was stored in v1 events. In v2, the event schema no longer includes it. The upcaster strips it out so the current constructor doesn't receive unknown fields:

```
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data.pop("legacy_code", None)
        return data
```

### Scenario 6: Computing a Derived Field

The v2 schema adds a `line_item_count` field that can be computed from existing data:

```
class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["line_item_count"] = len(data.get("items", []))
        return data
```

______________________________________________________________________

## Upcasters and Event-Sourced Aggregates

Upcasting is especially important for event-sourced aggregates because every aggregate reconstruction replays every event from the stream (or from the last snapshot). Without upcasting, `@apply` handlers must accommodate every historical schema variant. A snapshot itself does not go through this upcaster path; see [Snapshots](https://docs.proteanhq.com/dev/concepts/internals/event-upcasting/#snapshots) for what happens to a snapshot taken under an old schema.

**With upcasting**, `@apply` handlers are clean and only handle the current schema:

```
class Order(Aggregate, event_sourced=True):
    order_id = Identifier(identifier=True)
    total_amount = Float()
    currency = String()

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        # Always receives current v3 schema
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
```

When the event store contains events from different eras:

```
Position 0: OrderPlaced v1  {"order_id": "1", "amount": 100}
Position 1: OrderCredited v1  {"order_id": "1", "amount": 10}
Position 2: OrderPlaced v3  {"order_id": "1", "total_amount": 50, "currency": "EUR"}
```

The framework automatically applies upcasters to position 0 (v1→v2→v3) before passing it to the `@apply` handler. Positions 1 and 2 are already at their current version and pass through with zero overhead.

______________________________________________________________________

## Upcasters and Event Handlers / Projectors

Upcasting also applies to asynchronous event processing. When an event handler or projector reads events from a subscription, old events are upcast before reaching the `@handle` method:

```
revenue_by_currency: dict[str, float] = {}


def record_revenue(amount: float, currency: str) -> None:
    revenue_by_currency[currency] = revenue_by_currency.get(currency, 0.0) + amount


class AnalyticsHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Always receives current schema, even for historical replays
        record_revenue(event.total_amount, event.currency)
```

This means you can rebuild projections from scratch (replaying all events) and old events are automatically transformed to the current schema.

______________________________________________________________________

## Validation at Startup

During `domain.init()`, the framework validates all registered upcaster chains. The following errors are caught at startup (not at runtime):

### Duplicate upcasters

```
# fragment
# ERROR: Two upcasters for the same (event_type, from_version)
class UpcasterA(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2): ...

class UpcasterB(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2): ...
# → ConfigurationError: Duplicate upcaster for OrderPlaced from version 1
```

### Version cycles

```
# fragment
# ERROR: v1→v2 and v2→v1 creates a cycle
class Forward(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2): ...

class Backward(Upcaster, event_type=OrderPlaced, from_version=2, to_version=1): ...
# → ConfigurationError: Upcaster chain does not converge
```

### Non-convergent chains

```
# fragment
# ERROR: 1→2 and 3→4 leave two terminal versions
class BranchA(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2): ...

class BranchB(Upcaster, event_type=OrderPlaced, from_version=3, to_version=4): ...
# → ConfigurationError: does not converge to a single current version
```

### Missing event class for terminal version

```
# fragment
# ERROR: Chain ends at 99, but OrderPlaced.__version__ is 2
class WrongTarget(Upcaster, event_type=OrderPlaced, from_version=1, to_version=99): ...
# → ConfigurationError: no event is registered with type string ...v99
```

### Version gaps (`protean check`)

An event has a version gap when all its upcasters lead to the current `__version__` and an older version has no upcaster. For example, an event at `__version__` 3 with only a `2→3` upcaster has no path from version 1, and one with only a `1→3` upcaster has no path from version 2. An event above version 1 with no upcasters at all has a gap at every older version. `domain.init()` accepts all three. A payload at an uncovered version raises a `DeserializationError` when Protean reads it.

`protean check` reports the gap as an [`UPCASTER_GAP`](https://docs.proteanhq.com/dev/reference/fitness-functions/#upcaster-gap) **warning** that names the event and the uncovered versions. Protean cannot tell from the code whether the event store or a broker holds payloads at those versions, so `domain.init()` succeeds:

- If such payloads exist, add an upcaster for each missing version.
- If none exist, the gap is valid and you can ignore the warning. This is the case when the version never reached production, or when an [operator migration](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies) rewrote its events to a later version.

______________________________________________________________________

## Guidelines

### Do

- **One upcaster per version step**: Keep transformations small and focused. v1→v2 does one thing, v2→v3 does another.
- **Keep upcasters pure**: No I/O, no database queries, no external API calls. Upcasting runs on every deserialization and must be fast.
- **Test upcasters independently**: They are simple dict→dict functions and easy to unit test.
- **Place upcasters near the event they transform**: In the same module or a dedicated `upcasters.py` module within the same domain concept.
- **Bump `__version__`** on the event class whenever you register a new upcaster targeting it.

### Don't

- **Don't skip versions in the chain**: If the current version is v3, you need both v1→v2 and v2→v3 upcasters. A direct v1→v3 upcaster on its own is valid only for a [valid gap](#version-gaps-protean-check) at v2.
- **Don't modify the stored event**: Upcasting transforms data in memory during deserialization and never modifies the event store. Rewriting stored events is a separate, deliberate operator migration (see [Migration Strategies](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies)).
- **Don't use upcasting for semantic changes**: If the *meaning* of an event changes (not just its structure), create a new event type instead.
- **Don't perform expensive operations**: Upcasting happens synchronously during every read. A slow upcaster degrades aggregate loading and subscription processing.

______________________________________________________________________

## When to Use Upcasting vs. New Event Type

| Situation                                  | Approach                                                                                                                         |
| ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| Add optional field with default            | No upcaster needed, add `default=` (unless the new field moves a Protobuf field number, see below)                               |
| Add required field with computable default | Upcaster                                                                                                                         |
| Rename a field                             | `renamed_from` (an upcaster only if you are already bumping the version, or the rename moves a Protobuf field number, see below) |
| Change field type (e.g. string→int)        | Upcaster (bump the version)                                                                                                      |
| Change data structure (flat→nested)        | Upcaster (bump the version)                                                                                                      |
| Remove a field                             | Lenient mode drops it on read (an upcaster strips it only if you also bump the version)                                          |
| Change the meaning of a field              | **New event type**                                                                                                               |
| Fundamentally different business operation | **New event type**                                                                                                               |
| Event applies to a different aggregate     | **New event type**                                                                                                               |

Protean numbers an event's Protobuf fields in sorted name order. An added field that does not sort last, or a rename that changes where a field sorts, moves the numbers of other fields, and `protean ir diff` reports that as breaking (`field_number_changed`) within one `__version__`. For such a change, bump `__version__` and register an upcaster for the old version, which may return the payload unchanged.

______________________________________________________________________

## Limitations

- **No event type renaming**: If you rename an event class (e.g. `OrderCreated` → `OrderPlaced`), the type strings differ and upcasting can't convert events from the old type string to the new one. Use the "new event type" strategy instead.
- **No multi-event transformations**: An upcaster transforms one event at a time. Splitting one event into two or merging two events into one is not supported. Use compensating events or the copy-transform migration pattern.
- **No eager/batch migration**: Upcasting is lazy (on-read) and never rewrites the store. To rewrite the event store in a new format, use an operator migration, in-place transformation or copy-transform, documented under [Migration Strategies](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies).

______________________________________________________________________

See also

**Patterns:** [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Strategies for evolving event schemas over time.

**Related guides:**

- [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md): The broader event-evolution workflow, which covers upcasting together with `renamed_from` field renames, event `deprecated`/`superseded_by`, and opt-in lenient deserialization.
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Load aggregate state at a specific version or point in time.
