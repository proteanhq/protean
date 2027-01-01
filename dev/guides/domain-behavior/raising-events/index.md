# Raising Events

DDD CQRS ES

Here is how to raise an event from an aggregate or an entity, store it, and change an event-sourced aggregate with it. To learn what an event is for, see [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md).

## Raise an event from an aggregate

Define the event with `part_of` set to the aggregate. Call `self.raise_()` in the method that changes the state:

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
    balance: float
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

The aggregate collects its events in `_events`:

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
Out[4]: [AccountWithdrawn(account_number='1234', amount=500.0)]
```

The events stay in memory until you save the aggregate. Raising an event that belongs to another aggregate raises `ConfigurationError`.

## Raise an event from an entity

Call `self.raise_()` in the entity's method. Protean collects the event on the aggregate. Read the aggregate from `self._root`, for example to put its identifier on the event:

```
from datetime import date

from protean import Aggregate, Domain, Entity, Event
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field

domain = Domain()

type HoldId = str
type PatronId = str


class Patron(Aggregate):
    patron_id: PatronId = auto(identifier=True)
    name: str = field(max_length=50)
    status: str = field(choices=["ACTIVE", "INACTIVE"], default="ACTIVE")
    holds: list["Hold"] = field(default_factory=list)

    def cancel_hold(self, hold_id):
        hold = next((hold for hold in self.holds if hold.hold_id == hold_id), None)
        if hold is None:
            raise ObjectNotFoundError(f"No hold with id {hold_id}")
        hold.cancel_hold()


class HoldCanceled(Event, part_of="Patron"):
    hold_id: HoldId
    book_id: str
    patron_id: PatronId
    canceled_on: date = field(default_factory=date.today)


class Hold(Entity, part_of="Patron"):
    hold_id: HoldId = auto(identifier=True)
    book_id: str
    status: str = field(choices=["ACTIVE", "EXPIRED", "CANCELLED"], default="ACTIVE")
    placed_on: date = field(default_factory=date.today)

    def cancel_hold(self):
        self.status = "CANCELLED"
        self.raise_(
            HoldCanceled(
                hold_id=self.hold_id,
                book_id=self.book_id,
                patron_id=self._owner.patron_id,  # (1)
            )
        )
```

1. `Hold` is a direct child of `Patron`, so `self._owner` is the same `Patron` object as `self._root`. For an entity held by another entity, `_owner` is that entity.

## Save the aggregate to store its events

Add the aggregate to its repository. The commit stores the events in the event store and clears `_events`:

```
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: domain.repository_for(Account).add(account)
```

Inside a Unit of Work, such as a command handler, the events are stored when the Unit of Work commits. Outside one, `add()` commits by itself.

Protean stores the events that one aggregate object raises with `raise_()` in one stream, named `<stream_category>-<aggregate_id>`. [Fact events](#fact-events) have a stream of their own. To choose the category, see [Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md).

To react to a stored event, write an [event handler](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) or a [projector](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md). To publish events to a message broker as well, turn on the [outbox](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md).

## Change state with `@apply`

On an aggregate with `event_sourced=True`, only raise the event in the business method. Change the fields in a method marked `@apply`, which takes the event:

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

`raise_()` calls the `@apply` method. Follow these rules:

- Write an `@apply` method for every event. `raise_()` raises `IncorrectUsageError` for an event without one.
- Create a new aggregate with `_create_new()` in a factory method, and raise its first event there.
- Set the identifier in the first event's `@apply` method, from a value on the event. The identifier reads as `None` until you set it.
- Set every other field that refuses `None` there too. You can leave out a field with a constant default, a field with a `list`, `set` or `dict` factory, and a `timestamp()` field. The first event must carry all the values that make the aggregate valid.

When an invariant fails after the `@apply` method runs, `raise_()` raises `ValidationError`, undoes the field changes and drops the event. The raise\_() reference covers the other errors. [The first event](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/#the-first-event) explains how Protean checks a new aggregate.

On an aggregate that is not event-sourced, change the fields in the business method itself. Protean calls no `@apply` method there.

## Raise fact events

Set `fact_events=True` on the aggregate. The repository then raises a [fact event](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#fact-events), which holds the full state, when it saves a change:

```
import json

from protean import Aggregate, Domain, Entity
from protean.fields import auto, field

domain = Domain(name="Authentication")

type UserId = str


class User(Aggregate, fact_events=True):
    user_id: UserId = auto(identifier=True)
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

    event_message = domain.event_store.read(
        f"authentication::user-fact-{user.user_id}"
    )[0]
    event = event_message.to_domain_object()

    print(json.dumps(event.to_dict(), indent=4))

    """ Output:
    {
        "user_id": "532ab8bd-f5de-448e-8ac9-439e05b522ed",
        "name": "John Doe",
        "email": "john.doe@example.com",
        "status": null,
        "account": null,
        "_metadata": {
            "headers": {
                "id": "authentication::user-fact-532ab8bd-f5de-448e-8ac9-439e05b522ed-0.1",
                "time": "2027-01-01T19:28:27.946748+00:00",
                "type": "Authentication.UserFactEvent.v1",
                "stream": "authentication::user-fact-532ab8bd-f5de-448e-8ac9-439e05b522ed",
                "traceparent": null,
                "idempotency_key": null,
                "deadline": null
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": "c58faa0995e369e31635dd8287d37913b44719c2d7afee2a955f495fe8a09f04"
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
            "event_store": {
                "global_position": 1,
                "position": 0
            },
            "extensions": {}
        }
    }
    """
```

The event is named `<AggregateName>FactEvent`, here `UserFactEvent`. Its stream is `<stream_category>-fact-<aggregate_id>`, here `authentication::user-fact-<user id>`. The store returns a `Message`, and `to_domain_object()` turns it into a `UserFactEvent`.

An event-sourced aggregate gets one fact event for each save that holds new events. Any other aggregate gets one fact event for a save that holds at least one of these:

- a new aggregate
- a change to the aggregate's own fields
- a change to the fields of a child entity, at any depth
- a single child entity that is set, replaced or cleared
- a child entity added to a list or removed from it, or a new list assigned to the field

A save with none of them raises no fact event. The exception follows an `add()` that stored the aggregate's row and then failed before it raised the fact event. The next `add()` of the same object raises it.

The repository raises the event after it saves the child entities, so each child in the event has the same `timestamp()` values as its stored row.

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
