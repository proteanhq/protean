# Raising Events

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

An aggregate rarely exists in isolation. Its state changes often mean that
other parts of the system have to update as well. When an order is placed, the
system has to reserve inventory. When a user changes their email, the system
has to update downstream projections. Without a mechanism to communicate these
changes, aggregates become tightly coupled, and the system loses its ability to
evolve independently. In DDD, aggregates communicate these changes through
**Domain Events**.

## Delta Events

When an aggregate mutates, it should also raise one or more events that record
the state change in time. These events carry the state change within and beyond
the bounded context.

```python hl_lines="28"
--8<-- "guides/domain-behavior/002/domain.py:full"
```

The generated events are collected in the mutated aggregate:

```shell hl_lines="8 13-16"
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

Events accumulate in `_events` until the aggregate is persisted. If an
aggregate is never persisted (e.g. you construct it in a test and don't save
it), the events remain in memory and are never dispatched.

## Raising Events from Entities

Any entity in the aggregate cluster can raise events. But the events are
collected in the aggregate alone. Aggregates are also responsible for
consuming events and performing state changes on underlying entities (see
[below](#es-raise-apply)).

An entity that generates an event can reach its parent through the `_owner`
property. `_owner` is the aggregate only when the entity is a direct child of
the aggregate. Once the entity belongs to an aggregate, `_root` is always that
aggregate:

```python hl_lines="15 36"
--8<-- "guides/domain-behavior/010/domain.py:full"
```

1. `Hold` is a direct child of `Patron`, so `self._owner` here is the owning
   `Patron` object. `self._root` returns the same object.

## How `raise_()` Works

When you call `self.raise_(event)`, Protean:

1. **Verifies** the event is associated with this aggregate
   (`event.meta_.part_of` must match the aggregate class).
2. **Enriches** the event with metadata: the aggregate's identity, stream
   name, a monotonically increasing `sequence_id`, and a checksum.
3. **Appends** the event to `self._events`.
4. For **event-sourced aggregates**, additionally invokes the corresponding
   `@apply` handler inside `atomic_change()` to mutate state (see
   [below](#es-raise-apply)).

Events within a single aggregate are ordered by `sequence_id`, ensuring
consumers process them in the order they were raised.

!!!note
    `raise_()` cannot be called on a temporally-loaded aggregate (one loaded
    with a point-in-time query). Temporal aggregates are read-only.

## Dispatching Events {#stream-category}

Events are dispatched automatically when the aggregate is persisted through
a repository. You do not need to publish events manually. When you call `domain.repository_for(Aggregate).add(aggregate)`
within a Unit of Work, Protean persists the aggregate's accumulated events to
the event store and forwards them to registered brokers.

Events are published to streams based on the aggregate's [stream category](../../concepts/async-processing/stream-categories.md). Each event is stored in a stream named `<domain>::<stream_category>-<aggregate_id>`, ensuring that all events for a specific aggregate instance are grouped together and can be processed in order.

Learn more about how stream categories organize message flows in the [Stream Categories](../../concepts/async-processing/stream-categories.md) guide.

```shell hl_lines="5-7 9"
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: account._events
Out[3]: [<AccountWithdrawn: AccountWithdrawn object (
{'account_number': '1234', 'amount': 500.0})>]

In [4]: domain.repository_for(Account).add(account)  # Events are dispatched here
```

The events accumulated in `account._events` are written to the event store and
forwarded to brokers as part of the repository's persistence operation. After
persistence, the event list is cleared.

### What Happens Next

From there, the [async processing engine](../../concepts/async-processing/engine.md)
reads events through subscriptions and delivers them to:

- **[Event handlers](../consume-state/event-handlers.md)**: React to events
  and orchestrate side effects (e.g. syncing another aggregate, sending a
  notification).
- **[Projectors](../consume-state/projectors.md)**: Maintain read-optimized
  projections by processing events into denormalized views.
- **[Subscribers](../consume-state/subscribers.md)**: Consume messages from
  external brokers at the domain boundary.

The event store is the **source of truth** for the async processing engine.
Events are persisted durably before being delivered, so handlers can process
them even after restarts.

## Event Sourced Aggregates: `raise_()` and `@apply` {#es-raise-apply}

For **event-sourced aggregates** (`event_sourced=True`), `raise_()` does more
than collect events. It automatically invokes the corresponding `@apply`
handler to mutate the aggregate's state in-place. This makes `@apply` the
**single source of truth** for all state mutations, whether the aggregate is
processing live commands or being reconstructed from stored events.

```python
--8<-- "guides/domain-behavior/raising-events/001/domain.py:es_order"
```

Key points for ES aggregates:

- Business methods **only raise events**, and the `@apply` handler changes the
  state. Assigning or deleting a field outside an `@apply` handler raises
  `IncorrectUsageError`, on the aggregate and on each of its entities. So does
  an in-place change to a list, dict or set field, such as `append()` or
  `add()`. An `add_<field>()` or `remove_<field>()` call outside a handler
  raises it too, and so does a list call that changes a `HasMany` field.
- `raise_()` wraps the `@apply` call inside `atomic_change()`, so
  **invariants are checked** before and after the state change.
- Every event raised **must** have a corresponding `@apply` handler.
  Raising an event without one throws `IncorrectUsageError`.
- If the `@apply` handler or an invariant check raises, the event is not
  recorded. `raise_()` leaves the pending events and the version as they were.
  It then re-raises the error. When an invariant check fails, the field changes
  the handler made are undone too. When the handler raises its own error while it
  runs on this aggregate, its field changes stay. The identifier is the exception: it
  goes back to its earlier value when the first event's handler raises. If the handler breaks a
  post-invariant there and then raises, the invariant's `ValidationError` replaces
  the handler's error.
- Factory methods use `_create_new()` to create a blank aggregate
  with identity. The creation event's `@apply` handler populates
  all remaining state.
- The first event must set the identifier and every other field that starts as
  `None` and does not accept `None`. The identifier starts as `None`, even when it
  has a constant default. Any other field with a constant default, or with a
  `list`, `set` or `dict` factory, starts with a value. Protean sets a
  `timestamp()` field from the event's time. When the `@apply` handler
  leaves such a field unset, `raise_()` raises `ValidationError` keyed by the field.
- The state the first event gives a blank aggregate must pass every field check and
  every post-invariant. `raise_()` refuses the event when a check fails, even when a
  value passed to the constructor satisfies it. Carry that value on the event. A
  second `raise_()` call after the first one returns cannot complete the state.
- The first event's `@apply` handler runs once when each value of the aggregate has the
  type of a blank aggregate's value and equals (`==`) it. An identifier that Protean
  generated or that `_create_new()` set does not count. The handler runs twice when a
  value differs, when the aggregate holds a child entity, or when the constructor
  received an identifier. `raise_()` then applies the event to a
  blank aggregate first. An error in that first run propagates as it is, and the
  aggregate's own fields stay unchanged.
- The identifier reads as `None` in the first event's `@apply` handler until the
  handler assigns it, as it does on a load. Read the identifier from the event.

!!! note
    For standard (non-ES) aggregates, `raise_()` only collects
    events. It does not call `@apply` handlers. State is mutated directly in
    the business method, and `@apply` is not used.

## Fact Events

[Fact events](../domain-definition/events.md#fact-events) are automatically
generated by Protean when an aggregate opts in with `fact_events=True`. Unlike
delta events (which you raise explicitly in business methods), fact events are
generated during **repository persistence**. A fact event carries the full state
of the aggregate at that save.

An event-sourced aggregate gets one fact event each time the repository saves it
with new events, however many events the save holds.

A state-stored aggregate gets a fact event when the repository saves:

- a new aggregate
- a change to the aggregate's own fields
- a change to the fields of a child entity
- a `HasOne` child that is set, replaced or cleared
- a `HasMany` child that is added or removed, or a new list assigned to the field

A change to a child counts at any depth. A save that holds several of these
changes raises one fact event. A save with none of them raises no fact event,
except after a failed `add()`. When an `add()` stores the aggregate's row and then
fails before it raises the fact event, the next `add()` of the same object that
succeeds raises it.

The repository raises the event after it saves the child entities. The event
holds the same `auto_now`, `auto_now_add` and `timestamp(on="save")` values for
each child as the stored rows.

The event name has the format `<AggregateName>FactEvent`. The stream name is
`<stream_category>-fact-<aggregate_id>`, where `stream_category` is the
aggregate's [stream category](../../concepts/async-processing/stream-categories.md).

```python hl_lines="9 46-47"
--8<-- "guides/domain-definition/events/003/domain.py:full"
```

The fact event for the `User` aggregate in the above example is `UserFactEvent`.
The store returns it as a `Message`, and `to_domain_object()` turns it back
into a `UserFactEvent`. The output stream is
`authentication::user-fact-<user id>`, where `authentication` is the domain
name.

---

!!! seealso "See also"
    **Concept overview:** [Events](../../concepts/building-blocks/events.md): Domain events and their role in system communication.

    **Related guides:**

    - [Aggregate Mutation](aggregate-mutation.md): How state changes work inside aggregates.
    - [Invariants](invariants.md): Business rules checked before and after state changes.
    - [Event Handlers](../consume-state/event-handlers.md): Processing events to orchestrate side effects.
    - [Projections](../consume-state/projections.md): Building read models from event streams.
    - [Message Enrichment](message-enrichment.md): Automatically add custom metadata (user context, tenant ID, audit data) to every event.
    - [Correlation and Causation IDs](../observability/correlation-and-causation.md): Follow causal chains of commands and events.
    - [Evolving Events Over Time](../evolving-events.md): Evolve an event safely over time. Raising a **deprecated** event (marked with `deprecated=`/`superseded_by=`) emits a [`ProteanDeprecationWarning`](../../reference/versioning-policy.md#enforce-it-in-ci) at runtime that names its replacement.

    **Patterns:**

    - [Design Events for Consumers](../../patterns/design-events-for-consumers.md): Structuring events so consumers can process them reliably.
    - [Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md): Using fact events for cross-domain communication.
