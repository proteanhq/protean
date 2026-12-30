# Raising Events

DDD CQRS ES

An aggregate rarely exists in isolation. Its state changes often mean that other parts of the system have to update as well. When an order is placed, the system has to reserve inventory. When a user changes their email, the system has to update downstream projections. Without a mechanism to communicate these changes, aggregates become tightly coupled, and the system loses its ability to evolve independently. In DDD, aggregates communicate these changes through **Domain Events**.

## Delta Events

When an aggregate mutates, it should also raise one or more events that record the state change in time. These events carry the state change within and beyond the bounded context.

```
from protean import Aggregate, Domain, Event, invariant
from protean.exceptions import ValidationError
from protean.fields import field

banking = Domain()


class AccountWithdrawn(Event, part_of="Account"):
    account_number: str
    amount: float


class Account(Aggregate):
    account_number: str = field(max_length=50, unique=True)
    balance: float | None = None
    overdraft_limit: float = 0.0

    @invariant.post
    def balance_must_be_greater_than_or_equal_to_overdraft_limit(self):
        if self.balance < -self.overdraft_limit:
            raise ValidationError(
                {"_entity": ["Balance cannot be below overdraft limit"]}
            )

    def withdraw(self, amount: float):
        self.balance -= amount  # Update account state (mutation)

        self.raise_(AccountWithdrawn(account_number=self.account_number, amount=amount))
```

The generated events are collected in the mutated aggregate:

```
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: account.to_dict()
Out[3]:
{'account_number': '1234',
 'balance': 500.0,
 'overdraft_limit': 50.0,
 'id': '37fc8d10-1209-41d2-a6fa-4f7312912212',
 '_version': -1}

In [4]: account._events
Out[4]: [<AccountWithdrawn: AccountWithdrawn object (
{'account_number': '1234',
 'amount': 500.0})>]
```

Events accumulate in `_events` until the aggregate is persisted. If an aggregate is never persisted (e.g. you construct it in a test and don't save it), the events remain in memory and are never dispatched.

## Raising Events from Entities

Any entity in the aggregate cluster can raise events. But the events are collected in the aggregate alone. Aggregates are also responsible for consuming events and performing state changes on underlying entities (see [below](#es-raise-apply)).

An entity that generates an event can reach its parent through the `_owner` property. `_owner` is the aggregate only when the entity is a direct child of the aggregate. Once the entity belongs to an aggregate, `_root` is always that aggregate:

```
from datetime import date

from protean import Aggregate, Domain, Entity, Event
from protean.exceptions import ObjectNotFoundError
from protean.fields import field

domain = Domain()


class Patron(Aggregate):
    name: str = field(max_length=50)
    status: str = field(choices=["ACTIVE", "INACTIVE"], default="ACTIVE")
    holds: list["Hold"] = field(default_factory=list)

    def cancel_hold(self, hold_id):
        hold = next((hold for hold in self.holds if hold.id == hold_id), None)
        if hold is None:
            raise ObjectNotFoundError(f"No hold with id {hold_id}")
        hold.cancel_hold()


class HoldCanceled(Event, part_of="Patron"):
    hold_id: str
    book_id: str
    patron_id: str
    canceled_on: date = field(default_factory=date.today)


class Hold(Entity, part_of="Patron"):
    book_id: str
    status: str = field(choices=["ACTIVE", "EXPIRED", "CANCELLED"], default="ACTIVE")
    placed_on: date = field(default_factory=date.today)

    def cancel_hold(self):
        self.status = "CANCELLED"
        self.raise_(
            HoldCanceled(
                hold_id=self.id,
                book_id=self.book_id,
                patron_id=self._owner.id,  # (1)
            )
        )
```

1. `Hold` is a direct child of `Patron`, so `self._owner` here is the owning `Patron` object. `self._root` returns the same object.

## How `raise_()` Works

When you call `self.raise_(event)`, Protean:

1. **Verifies** the event is associated with this aggregate (`event.meta_.part_of` must match the aggregate class).
1. **Enriches** the event with metadata: the aggregate's identity, stream name, a monotonically increasing `sequence_id`, and a checksum.
1. **Appends** the event to `self._events`.
1. For **event-sourced aggregates**, additionally invokes the corresponding `@apply` handler inside `atomic_change()` to mutate state (see [below](#es-raise-apply)).

Events within a single aggregate are ordered by `sequence_id`, ensuring consumers process them in the order they were raised.

Note

`raise_()` cannot be called on a temporally-loaded aggregate (one loaded with a point-in-time query). Temporal aggregates are read-only.

## Dispatching Events

Events are dispatched automatically when the aggregate is persisted through a repository. You do not need to publish events manually. When you call `domain.repository_for(Aggregate).add(aggregate)` within a Unit of Work, Protean persists the aggregate's accumulated events to the event store and forwards them to registered brokers.

Events are published to streams based on the aggregate's [stream category](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md). Each event is stored in a stream named `<domain>::<stream_category>-<aggregate_id>`, ensuring that all events for a specific aggregate instance are grouped together and can be processed in order.

Learn more about how stream categories organize message flows in the [Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) guide.

```
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: account._events
Out[3]: [<AccountWithdrawn: AccountWithdrawn object (
{'account_number': '1234', 'amount': 500.0})>]

In [4]: domain.repository_for(Account).add(account)  # Events are dispatched here
```

The events accumulated in `account._events` are written to the event store and forwarded to brokers as part of the repository's persistence operation. After persistence, the event list is cleared.

### What Happens Next

From there, the [async processing engine](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md) reads events through subscriptions and delivers them to:

- **[Event handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md)**: React to events and orchestrate side effects (e.g. syncing another aggregate, sending a notification).
- **[Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md)**: Maintain read-optimized projections by processing events into denormalized views.
- **[Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)**: Consume messages from external brokers at the domain boundary.

The event store is the **source of truth** for the async processing engine. Events are persisted durably before being delivered, so handlers can process them even after restarts.

## Event Sourced Aggregates: `raise_()` and `@apply`

For **event-sourced aggregates** (`event_sourced=True`), `raise_()` does more than collect events. It automatically invokes the corresponding `@apply` handler to mutate the aggregate's state in-place. This makes `@apply` the **single source of truth** for all state mutations, whether the aggregate is processing live commands or being reconstructed from stored events.

```
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_name: str = field(max_length=150)


class OrderConfirmed(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    customer_name: str = field(max_length=150)
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_name):
        order = cls._create_new()
        order.raise_(
            OrderPlaced(
                order_id=str(order.id),
                customer_name=customer_name,
            )
        )
        return order

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=self.id))

    @apply
    def when_placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PENDING"

    @apply
    def when_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"
```

Key points for ES aggregates:

- Business methods **only raise events**, and the `@apply` handler changes the state. Assigning or deleting a field outside an `@apply` handler raises `IncorrectUsageError`, on the aggregate and on each of its entities. So does an in-place change to a list, dict or set field, such as `append()` or `add()`. An `add_<field>()` or `remove_<field>()` call outside a handler raises it too, and so does a list call that changes a `HasMany` field.
- `raise_()` wraps the `@apply` call inside `atomic_change()`, so **invariants are checked** before and after the state change.
- Every event raised **must** have a corresponding `@apply` handler. Raising an event without one throws `IncorrectUsageError`.
- If the `@apply` handler or an invariant check raises, the event is not recorded. `raise_()` leaves the pending events and the version as they were. It then re-raises the error. When an invariant check fails, the field changes the handler made are undone too. When the handler raises its own error while it runs on this aggregate, its field changes stay. The identifier is the exception: it goes back to its earlier value when the first event's handler raises. If the handler breaks a post-invariant there and then raises, the invariant's `ValidationError` replaces the handler's error.
- Factory methods use `_create_new()` to create a blank aggregate with identity. The creation event's `@apply` handler populates all remaining state.
- The first event must set the identifier and every other field that starts as `None` and does not accept `None`. The identifier starts as `None`, even when it has a constant default. Any other field with a constant default, or with a `list`, `set` or `dict` factory, starts with a value. Protean sets a `timestamp()` field from the event's time. When the `@apply` handler leaves such a field unset, `raise_()` raises `ValidationError` keyed by the field.
- The state the first event gives a blank aggregate must pass every field check and every post-invariant. `raise_()` refuses the event when a check fails, even when a value passed to the constructor satisfies it. Carry that value on the event. A second `raise_()` call after the first one returns cannot complete the state.
- The first event's `@apply` handler runs once when each value of the aggregate has the type of a blank aggregate's value and equals (`==`) it. An identifier that Protean generated or that `_create_new()` set does not count. The handler runs twice when a value differs, when the aggregate holds a child entity, or when the constructor received an identifier. `raise_()` then applies the event to a blank aggregate first. An error in that first run propagates as it is, and the aggregate's own fields stay unchanged.
- The identifier reads as `None` in the first event's `@apply` handler until the handler assigns it, as it does on a load. Read the identifier from the event.

Note

For standard (non-ES) aggregates, `raise_()` only collects events. It does not call `@apply` handlers. State is mutated directly in the business method, and `@apply` is not used.

## Fact Events

[Fact events](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events) are automatically generated by Protean when an aggregate opts in with `fact_events=True`. Unlike delta events (which you raise explicitly in business methods), fact events are generated during **repository persistence**. A fact event carries the full state of the aggregate at that save.

An event-sourced aggregate gets one fact event each time the repository saves it with new events, however many events the save holds.

A state-stored aggregate gets a fact event when the repository saves:

- a new aggregate
- a change to the aggregate's own fields
- a change to the fields of a child entity
- a `HasOne` child that is set, replaced or cleared
- a `HasMany` child that is added or removed, or a new list assigned to the field

A change to a child counts at any depth. A save that holds several of these changes raises one fact event. A save with none of them raises no fact event, unless an earlier `add()` of the same object stored the aggregate's row and failed before it raised the fact event.

The repository raises the event after it saves the child entities. The event holds the same `auto_now`, `auto_now_add` and `timestamp(on="save")` values for each child as the stored rows.

The event name has the format `<AggregateName>FactEvent`. The stream name is `<stream_category>-fact-<aggregate_id>`, where `stream_category` is the aggregate's [stream category](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md).

```
import json

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Authentication")


class User(Aggregate, fact_events=True):
    name: str = field(max_length=50)
    email: str
    status: str | None = field(choices=["ACTIVE", "ARCHIVED"], default=None)

    account: "Account | None" = None


class Account(Entity, part_of=User):
    password_hash: str | None = field(max_length=512, default=None)


domain.init()
with domain.domain_context():
    user = User(name="John Doe", email="john.doe@example.com")

    # Persist the user
    domain.repository_for(User).add(user)

    event_message = domain.event_store.read(f"authentication::user-fact-{user.id}")[0]
    event = event_message.to_domain_object()

    print(json.dumps(event.to_dict(), indent=4))

    """ Output:
    {
        "name": "John Doe",
        "email": "john.doe@example.com",
        "status": null,
        "account": null,
        "id": "1c0d7a89-2fb1-4851-aede-f01558adbd55",
        "_metadata": {
            "headers": {
                "id": "authentication::user-fact-1c0d7a89-2fb1-4851-aede-f01558adbd55-0.1",
                "time": "2026-10-03T18:12:18.530420+00:00",
                "type": "Authentication.UserFactEvent.v1",
                "stream": "authentication::user-fact-1c0d7a89-2fb1-4851-aede-f01558adbd55",
                "traceparent": null,
                "idempotency_key": null,
                "deadline": null
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": "2ae1c1615f1f1714a44bec40a4505fdcc7325027abe17e86851ce3b709d1a12a"
            },
            "domain": {
                "fqn": "abc.UserFactEvent",
                "kind": "EVENT",
                "origin_stream": null,
                "stream_category": "authentication::user",
                "version": 1,
                "sequence_id": "0.1",
                "asynchronous": true,
                "expected_version": null,
                "priority": 0,
                "correlation_id": null,
                "causation_id": null
            },
            "event_store": null,
            "extensions": {}
        }
    }
    """
```

The fact event for the `User` aggregate in the above example is `UserFactEvent`. The store returns it as a `Message`, and `to_domain_object()` turns it back into a `UserFactEvent`. The output stream is `authentication::user-fact-<user id>`, where `authentication` is the domain name.

______________________________________________________________________

See also

**Concept overview:** [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md): Domain events and their role in system communication.

**Related guides:**

- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): How state changes work inside aggregates.
- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules checked before and after state changes.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Processing events to orchestrate side effects.
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Building read models from event streams.
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): Automatically add custom metadata (user context, tenant ID, audit data) to every event.
- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Follow causal chains of commands and events.
- [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md): Evolve an event safely over time. Raising a **deprecated** event (marked with `deprecated=`/`superseded_by=`) emits a [`ProteanDeprecationWarning`](https://docs.proteanhq.com/dev/reference/versioning-policy/#enforce-it-in-ci) at runtime that names its replacement.

**Patterns:**

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Structuring events so consumers can process them reliably.
- [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): Using fact events for cross-domain communication.
