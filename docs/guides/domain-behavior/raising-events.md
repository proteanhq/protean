# Raising Events

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to raise an event from an aggregate or an entity, store it, and change
an event-sourced aggregate with it. To learn what an event is for, see
[Events](../../concepts/building-blocks/events.md).

## Raise an event from an aggregate

Define the event with `part_of` set to the aggregate. Call `self.raise_()` in the
method that changes the state:

```python hl_lines="28"
--8<-- "guides/domain-behavior/002/domain.py:full"
```

The aggregate collects its events in `_events`:

```shell hl_lines="8 13-14"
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

The events stay in memory until you save the aggregate. Raising an event that
belongs to another aggregate raises `ConfigurationError`.

## Raise an event from an entity {#raising-events-from-entities}

Call `self.raise_()` in the entity's method. Protean collects the event on the
aggregate. Read the aggregate from `self._root`, for example to put its identifier
on the event:

```python hl_lines="20-23 45"
--8<-- "guides/domain-behavior/010/domain.py:full"
```

1. `Hold` is a direct child of `Patron`, so `self._owner` is the same `Patron`
   object as `self._root`. For an entity held by another entity, `_owner` is that
   entity.

## Save the aggregate to store its events {#stream-category}

Add the aggregate to its repository. The commit stores the events in the event
store and clears `_events`:

```shell hl_lines="5"
In [1]: account = Account(account_number="1234", balance=1000.0, overdraft_limit=50.0)

In [2]: account.withdraw(500.0)

In [3]: domain.repository_for(Account).add(account)
```

Inside a Unit of Work, such as a command handler, the events are stored when the
Unit of Work commits. Outside one, `add()` commits by itself.

Protean stores the events that one aggregate object raises with `raise_()` in one
stream, named `<stream_category>-<aggregate_id>`. [Fact events](#fact-events) have a
stream of their own. To choose the category, see
[Stream Categories](../../concepts/async-processing/stream-categories.md).

To react to a stored event, write an
[event handler](../consume-state/event-handlers.md) or a
[projector](../consume-state/projectors.md). To publish events to a message broker as
well, turn on the [outbox](../../concepts/async-processing/outbox.md).

## Change state with `@apply` {#es-raise-apply}

On an aggregate with `event_sourced=True`, only raise the event in the business
method. Change the fields in a method marked `@apply`, which takes the event:

```python
--8<-- "guides/domain-behavior/raising-events/001/domain.py:es_order"
```

`raise_()` calls the `@apply` method. Follow these rules:

- Write an `@apply` method for every event. `raise_()` raises
  `IncorrectUsageError` for an event without one.
- Create a new aggregate with `_create_new()` in a factory method, and raise its
  first event there.
- Set the identifier in the first event's `@apply` method, from a value on the
  event. The identifier reads as `None` until you set it.
- Set every other field that refuses `None` there too. You can leave out a field with a
  constant default, a field with a `list`, `set` or `dict` factory, and a
  `timestamp()` field. The first event must carry all the values that make the
  aggregate valid.

When an invariant fails after the `@apply` method runs, `raise_()` raises
`ValidationError`, undoes the field changes and drops the event. The
[`raise_()` reference][protean.Aggregate.raise_] covers the other errors.
[The first event](../../concepts/internals/event-sourcing.md#the-first-event)
explains how Protean checks a new aggregate.

On an aggregate that is not event-sourced, change the fields in the business method
itself. Protean calls no `@apply` method there.

## Raise fact events {#fact-events}

Set `fact_events=True` on the aggregate. The repository then raises a
[fact event](../../concepts/building-blocks/events.md#fact-events), which holds the
full state, when it saves a change:

```python hl_lines="11 49-50"
--8<-- "guides/domain-definition/events/003/domain.py:full"
```

The event is named `<AggregateName>FactEvent`, here `UserFactEvent`. Its stream is
`<stream_category>-fact-<aggregate_id>`, here `authentication::user-fact-<user id>`.
The store returns a `Message`, and `to_domain_object()` turns it into a
`UserFactEvent`.

An event-sourced aggregate gets one fact event for each save that holds new events.
Any other aggregate gets one fact event for a save that holds at least one of these:

- a new aggregate
- a change to the aggregate's own fields
- a change to the fields of a child entity, at any depth
- a single child entity that is set, replaced or cleared
- a child entity added to a list or removed from it, or a new list assigned to the
  field

A save with none of them raises no fact event. The exception follows an `add()`
that stored the aggregate's row and then failed before it raised the fact event. The
next `add()` of the same object raises it.

The repository raises the event after it saves the child entities, so each child in
the event has the same `timestamp()` values as its stored row.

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
