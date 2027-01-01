# Event Upcasting

Here is how to read events that were stored before their class changed. You write an upcaster, a class that converts an old payload to the current schema. To learn when Protean runs an upcaster, see [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#upcasters).

## Define an upcaster

1. Change the event class, and increase its `__version__`.
1. Subclass `Upcaster`. Name the event in `event_type`, the stored version in `from_version`, and the next version in `to_version`. Put the class in the module of the event, or in an `upcasters.py` module beside it.
1. Write an `upcast()` method that takes the old payload as a dict and returns the new one.

```
from protean import Aggregate, Domain, Event, Upcaster
from protean.fields import auto

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id: str
    amount: float
    currency: str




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

Each value in the dict is in its stored form, such as text for a `datetime`. Protean calls `upcast()` on every read of an old event, so use only the values in the payload. A database query or a network call there slows down every read.

The Upcaster reference lists every class keyword.

## Change the payload

### Add a required field

Here version 1 of `OrderPlaced` has no `currency`:

```
class OrderPlaced(Event, part_of=Order):
    order_id: str
    amount: float
```

Version 2 requires it:

```
class OrderPlaced(Event, part_of=Order):
    __version__ = 2
    order_id: str
    amount: float
    currency: str
```

Set the value that is true for every old event:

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

### Split a field

Remove the old field from the payload, and add the new ones. Here `customer_name` becomes `first_name` and `last_name`:

```
from protean import Aggregate, Domain, Event, Upcaster, ValueObject
from protean.fields import auto

domain = Domain(name="Customers")


class Address(ValueObject):
    street: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)


class CustomerRegistered(Event, part_of=Customer):
    __version__ = 3
    customer_id: str
    first_name: str
    last_name: str | None = None
    address: Address | None = None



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

`split(" ", 1)` splits on the first space only, so "Mary Ann Evans" becomes "Mary" and "Ann Evans". A stored event without `customer_name` raises `DeserializationError`.

To rename a field without splitting it, leave out the upcaster and declare the new field with [`renamed_from`](https://docs.proteanhq.com/dev/reference/fields/arguments/#renamed_from).

### Move fields into a value object

Build a dict with the value object's fields:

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

### Convert an event through several versions

Write one upcaster for each step. Protean runs them in order:

```
from protean import Aggregate, Domain, Event, EventHandler, Upcaster
from protean.core.aggregate import apply
from protean.fields import auto
from protean.utils.mixins import handle

domain = Domain(name="Ordering")


# v1: original schema
# v2: added currency
# v3: renamed amount → total_amount


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: str
    total_amount: float
    currency: str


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

A stored version 1 event goes through both upcasters, and a version 2 event goes through the second one.

This example renames `amount` in the second step to show two steps together. A rename on its own needs an upcaster only when it [moves a Protobuf field number](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#renaming-a-field).

### Remove a field

Take the field out of the payload. By default, the current class refuses a field that it does not declare:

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

### Compute a field from the others

Calculate the value from the old payload:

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

## Write handlers for the current version

Write each `@apply` method for the current schema only. Protean converts an old event before the method receives it:

```
class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    total_amount: float | None = None
    currency: str | None = None

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        # Always receives current v3 schema
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
```

Do the same in event handlers and projectors:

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

## Test an upcaster

Create the upcaster, pass a stored payload to `upcast()`, and compare the returned dict. Test each step on its own. Then create the event from the result of the last step, to check that the payload fits the current class.

## Fix an error at startup

`domain.init()` raises `ConfigurationError` when it cannot match an upcaster to a registered event, or when the upcasters of an event do not form one chain that ends at its `__version__`:

- **"Duplicate upcaster"**: Two upcasters start at the same version. Delete one.
- **"does not converge"**: The versions form a cycle, or end at two versions. Add the missing step, or correct `to_version`.
- **"Cycle detected"**: Some versions form a cycle beside a chain that ends. Correct the `to_version` that points back.
- **"no event is registered with type string"**: The last `to_version` and the event's `__version__` differ, or the name in `event_type` matches no event. Change one of the versions, or correct the name.
- **"is another class"**: `event_type` is a class that the domain has not registered, and a registered event or command has the same name. Point `event_type` at the registered event.

The [`Upcaster` errors](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#upcaster-errors) also cover a wrong option and a failed read.

## Fix a version gap

A version gap is an older version of an event that no upcaster converts. An event at version 3 with only a `2→3` upcaster has a gap at version 1. An event above version 1 with no upcasters has a gap at every older version.

`domain.init()` accepts a gap. Reading a payload at that version raises `DeserializationError`. Run `protean check` to find the gaps. It reports each event with a gap as an [`UPCASTER_GAP`](https://docs.proteanhq.com/dev/reference/fitness-functions/#upcaster-gap) warning that names the versions.

- **Stored payloads exist at the version**: Add an upcaster that starts there.
- **No stored payload exists at the version**: Ignore the warning. This is the case when the version never reached production, or when a [migration](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies) rewrote its events to a later version.

## Choose another way when an upcaster does not fit

- **The meaning of the event changed**: Create a new event type.
- **You renamed the event class**: Keep the old class registered, because its name is part of the type of every stored event.
- **One event becomes two, or two become one**: Create new event types. An upcaster converts one event at a time. For the events already stored, raise compensating events or use the [copy-transform pattern](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#the-copy-transform-pattern).
- **The stored events must change**: Use a [migration strategy](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#migration-strategies). An upcaster never changes the event store.

The [decision guide](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/#decision-guide) lists the way to make each kind of change.

______________________________________________________________________

See also

**Patterns:** [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Strategies for evolving event schemas over time.

**Related guides:**

- [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md): The broader event-evolution workflow, which covers upcasting together with `renamed_from` field renames, event `deprecated`/`superseded_by`, and opt-in lenient deserialization.
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Load aggregate state at a specific version or point in time.
