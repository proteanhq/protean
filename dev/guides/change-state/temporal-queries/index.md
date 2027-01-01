# Temporal Queries

ES

Here is how to load an event-sourced aggregate as it was at an earlier version or time. To learn how Protean rebuilds a past state, see [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/#past-states).

The examples on this page use this event-sourced `Order`. The order `order-123` has seven events, and `cutoff` is a moment between the fourth and the fifth:

```
from datetime import UTC, datetime
from typing import cast

from protean import (
    Aggregate,
    Domain,
    Event,
    EventSourcedRepository,
    UnitOfWork,
    apply,
)
from protean.fields import auto

domain = Domain(name="Shop")

type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer: str


class ItemAdded(Event, part_of="Order"):
    order_id: OrderId
    product: str
    quantity: int


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer: str
    item_count: int = 0

    @classmethod
    def place(cls, order_id: OrderId, customer: str) -> "Order":
        order = cls(order_id=order_id, customer=customer)
        order.raise_(OrderPlaced(order_id=order_id, customer=customer))
        return order

    def add_item(self, product: str, quantity: int) -> None:
        self.raise_(
            ItemAdded(order_id=self.order_id, product=product, quantity=quantity)
        )

    @apply
    def placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.customer = event.customer
        self.item_count = 0

    @apply
    def item_added(self, event: ItemAdded) -> None:
        self.item_count += event.quantity


domain.init()

with domain.domain_context():
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # Versions 0 to 3: the order is placed and three items are added
    order = Order.place("order-123", customer="Alice")
    for product in ("pen", "ink", "paper"):
        order.add_item(product, quantity=1)
    repo.add(order)

    cutoff = datetime.now(UTC)

    # Versions 4 to 6: three more items, written after `cutoff`
    order = repo.get("order-123")
    for product in ("stapler", "tape", "glue"):
        order.add_item(product, quantity=2)
    repo.add(order)
```

`repository_for()` declares `Repository` as its return type. The `cast()` tells a type checker that this repository is an `EventSourcedRepository`, whose `get()` takes a version or a time.

## Load an aggregate at a version

Pass `at_version` to `get()`. Count from 0: version 0 is the state after the first event, and version 1 is the state after the second.

```
with domain.domain_context():
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # State after the 6th event (version 5)
    order_v5 = repo.get("order-123", at_version=5)

    assert order_v5._version == 5
```

To see what one event changed, load the version before it and the version after it, and compare the two.

## Load an aggregate at a time

Pass a `datetime` as `as_of`. Protean replays the events written on or before it:

```
with domain.domain_context():
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # The order as it stood at `cutoff`, before the last three items.
    # `cutoff` can be any datetime, for example
    # datetime(2026, 2, 20, 12, 0, 0, tzinfo=UTC) for noon on February 20.
    order_then = repo.get("order-123", as_of=cutoff)
```

`as_of` reads the **write timestamp**, the moment the event store stored the event. It does not read a business timestamp in the event's payload.

Pass `at_version` or `as_of`, and never both.

A temporal query reads the event store even inside a Unit of Work that already loaded the aggregate, so you can compare the two there:

```
with domain.domain_context():
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    with UnitOfWork():
        current = repo.get("order-123")
        current.add_item("pencil", quantity=1)  # Mutated in memory
        repo.add(current)  # Tracked in the identity map until commit
        assert repo.get("order-123") is current  # Served from the identity map

        historical = repo.get("order-123", at_version=0)  # Fresh from events
        assert historical._version == 0  # Not affected by in-memory mutation
```

## Change the latest version instead of a past one

A past state is read-only. Calling `raise_()` on it raises `IncorrectUsageError`:

```
# fragment
order_v5 = repo.get("order-123", at_version=5)
order_v5.raise_(SomeEvent(...))  # Raises IncorrectUsageError
```

Assigning a field raises `IncorrectUsageError` too, as it does outside an `@apply` method on any event-sourced aggregate.

To change the aggregate, load it with a plain `get()`. When your code can receive either kind, read `_is_temporal`:

```
assert order_v5._is_temporal is True
```

## Get `None` for a missing state

Call `get_or_none()` with the same arguments when a missing state is a normal outcome. It returns `None` where `get()` raises `ObjectNotFoundError`:

- The identifier has no event stream.
- `at_version` is past the last version in the stream.
- `as_of` is earlier than the first event in the stream.
- `protean eventstore prune` deleted an event that the load needs.

```
from datetime import datetime
from typing import cast

from protean import EventSourcedRepository

def items_or_zero(order_id: str) -> int:
    repo = domain.repository_for(Order)

    # Returns None when the order has no event stream
    order = repo.get_or_none(order_id)
    if order is None:
        return 0
    return order.item_count


def items_at_version(order_id: str, version: int) -> int | None:
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # Returns None when the stream has no event at that version
    order = repo.get_or_none(order_id, at_version=version)
    return None if order is None else order.item_count


def items_as_of(order_id: str, as_of: datetime) -> int | None:
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # Returns None when the stream has no events on or before as_of
    order = repo.get_or_none(order_id, as_of=as_of)
    return None if order is None else order.item_count
```

## Find the cause of an error

- **`ObjectNotFoundError`**: Check the identifier, then the version or time you asked for. For a version past the end, the message gives the latest version.
- **`ValidationError`**: The past state breaks a field check or a `post` invariant. Check for a rule that you added after the event was stored.
- **`IncorrectUsageError`**: You passed both `at_version` and `as_of`, or you called `raise_()` or assigned a field on a past state.

The EventSourcedRepository.get reference lists every error.

______________________________________________________________________

See also

**Concept overview:** [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md): How events, snapshots and past states fit together.

**Related guides:**

- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): Transform historical event schemas during replay.
- [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): Standard aggregate querying with QuerySets.
- [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md): Load a long event stream faster.

**Patterns:**

- [Temporal Queries for Audit, Debugging, and Compliance](https://docs.proteanhq.com/dev/patterns/temporal-queries/index.md): Use past states in investigations and reports.
