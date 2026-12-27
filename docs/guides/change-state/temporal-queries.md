# Temporal Queries

<span class="pathway-tag pathway-tag-es">ES</span>

Event sourcing preserves the complete history of every aggregate as a sequence
of domain events. Temporal queries let you reconstitute an aggregate at any
historical point without any extra infrastructure. They answer questions such
as "what was the state of this order yesterday?" or "what did the account look
like at version 5?"

The examples on this page use this event-sourced `Order`. The order
`order-123` has seven events, and `cutoff` is a moment between the fourth and
the fifth:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:aggregate"

--8<-- "guides/change-state/temporal-queries/001/domain.py:history"
```

## By version

Pass `at_version` to `get()` to reconstitute an aggregate at a specific event
version. Versions are 0-indexed: version 0 is the state after the first event,
version 1 after the second, and so on.

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:at_version"
```

Use `at_version` to compare state before and after a particular event, or to
debug unexpected state transitions.

## By timestamp

Pass `as_of` to `get()` to reconstitute an aggregate as it existed at a
particular moment in time. Only events written on or before the given
`datetime` are replayed.

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:as_of"
```

!!! note
    The `as_of` parameter uses the event's **write timestamp**. The moment the
    event was persisted to the event store, not any business-level timestamp
    embedded in the event payload.

## Read-only aggregates

Temporal aggregates are **read-only**. Calling `raise_()` on them raises
`IncorrectUsageError`:

```python
# fragment
order_v5 = repo.get("order-123", at_version=5)
order_v5.raise_(SomeEvent(...))  # Raises IncorrectUsageError
```

Assigning a field raises `IncorrectUsageError` too, as it does outside an
`@apply` method on any event-sourced aggregate.

You can check whether an aggregate was loaded temporally via the
`_is_temporal` attribute:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:is_temporal"
```

The read-only guard on temporal aggregates prevents accidental writes to
historical state. If you need to modify an aggregate, load it at its current
version with a plain `get()`.

## Mutual exclusivity

`at_version` and `as_of` cannot be used together. Passing both raises
`IncorrectUsageError`:

```python
# fragment
# This raises IncorrectUsageError
repo.get("order-123", at_version=5, as_of=cutoff)
```

## Interaction with snapshots

A [snapshot](./snapshots.md) caches an aggregate's state so that a load replays
fewer events.

Temporal queries use a snapshot only when it gives the correct historical
state:

- **`at_version`** uses existing snapshots when the snapshot version is
  at or before the requested version. If the snapshot is newer than the
  requested version, it is skipped and events are replayed from the beginning.
  When a prune deleted an event in that range, the replay raises
  `ObjectNotFoundError`.
- **`as_of`** skips snapshots and replays from the first event on a stream
  that holds every position from 0, because a snapshot's creation time does not
  correspond to any particular aggregate state timestamp. On a pruned stream,
  it loads the version of the last kept event written by the given time, as
  `at_version` does. When a kept event before that one was written after the
  given time, the load raises `ObjectNotFoundError`.

A pruned stream is one that
[`protean eventstore prune`](../../reference/cli/data/eventstore.md#protean-eventstore-prune)
has trimmed, so positions are missing from it.

## Past states that fail the checks

A temporal query [checks the state](./snapshots.md#aggregates-that-fail-their-checks)
after the last event it applies. The load raises `ValidationError` when that past state
breaks a field check or a `post` invariant, even when the latest version passes. A
rule that you added after the event was stored can refuse a past state in this way.

## Identity map bypass

Temporal queries always bypass the Unit of Work's identity map. The identity
map holds the aggregate when the current transaction loaded or saved it
earlier. A temporal query still replays events from the event store, so the
historical state is accurate:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:identity_map"
```

## Error handling

| Scenario | Exception |
|----------|-----------|
| Aggregate does not exist | `ObjectNotFoundError` |
| `at_version` higher than latest version | `ObjectNotFoundError` (message includes the latest available version) |
| `as_of` before the first event | `ObjectNotFoundError` |
| A load that needs an event `protean eventstore prune` deleted | `ObjectNotFoundError` |
| The past state fails a field check or a `post` invariant | `ValidationError` |
| Both `at_version` and `as_of` provided | `IncorrectUsageError` |
| `raise_()` on a temporal aggregate | `IncorrectUsageError` |

To get `None` instead of `ObjectNotFoundError`, call
[`get_or_none()`](./repositories.md#get_or_none-on-an-event-sourced-repository)
with the same arguments.

---

!!! seealso "See also"
    **Related guides:**

    - [Event Upcasting](../consume-state/event-upcasting.md): Transform historical event schemas during replay.
    - [Retrieve Aggregates](./retrieve-aggregates.md): Standard aggregate querying with QuerySets.
