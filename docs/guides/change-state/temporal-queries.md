# Temporal Queries

<span class="pathway-tag pathway-tag-es">ES</span>

Here is how to load an event-sourced aggregate as it was at an earlier version or
time. To learn how Protean rebuilds a past state, see
[Event Sourcing](../../concepts/architecture/event-sourcing.md#past-states).

The examples on this page use this event-sourced `Order`. The order
`order-123` has seven events, and `cutoff` is a moment between the fourth and
the fifth:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:aggregate"

--8<-- "guides/change-state/temporal-queries/001/domain.py:history"
```

`repository_for()` declares `Repository` as its return type. The `cast()` tells a type
checker that this repository is an `EventSourcedRepository`, whose `get()` takes a
version or a time.

## Load an aggregate at a version

Pass `at_version` to `get()`. Count from 0: version 0 is the state after the
first event, and version 1 is the state after the second.

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:at_version"
```

To see what one event changed, load the version before it and the version after it,
and compare the two.

## Load an aggregate at a time

Pass a `datetime` as `as_of`. Protean replays the events written on or before it:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:as_of"
```

`as_of` reads the **write timestamp**, the moment the event store stored the event. It
does not read a business timestamp in the event's payload. Pass `as_of` in UTC. Protean
compares a `datetime` without a timezone as a UTC time. With the Message DB event store,
Protean ignores the offset of a `datetime` in another timezone and loads the wrong state.
Convert that `datetime` first with `as_of.astimezone(UTC)`.

Pass `at_version` or `as_of`, and never both.

A temporal query reads the event store even inside a Unit of Work that already
loaded the aggregate, so you can compare the two there:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:identity_map"
```

## Change the latest version instead of a past one {#read-only-aggregates}

A past state is read-only. Calling `raise_()` on it raises `IncorrectUsageError`:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:read_only"
```

Assigning a field raises `IncorrectUsageError` too, as it does outside an `@apply`
method on any event-sourced aggregate.

To change the aggregate, load it with a plain `get()`. When your code can receive
either kind, read `_is_temporal`:

```python
--8<-- "guides/change-state/temporal-queries/001/domain.py:is_temporal"
```

## Get `None` for a missing state

Call `get_or_none()` with the same arguments when a missing state is a normal
outcome. It returns `None` where `get()` raises `ObjectNotFoundError`:

- The identifier has no event stream.
- `at_version` is past the last version in the stream.
- `as_of` is earlier than the first event in the stream.
- `protean eventstore prune` deleted an event that the load needs.

```python
--8<-- "guides/change-state/repositories/005/domain.py:imports"
--8<-- "guides/change-state/repositories/005/domain.py:event_sourced_get_or_none"
```

## Write an application service for past states

Put the temporal queries in an application service when support or audit tools need
them. This service loads an order at a version or at a time, and `compare()` returns
the fields that differ between two versions. Write the class above `domain.init()`, so
that `domain.init()` registers it:

```python
# fragment
--8<-- "guides/change-state/temporal-queries/002/domain.py:service"
```

## Serve past states from an API

Add an endpoint for each query to the same file. `DomainContextMiddleware` opens the domain context that
the service needs:

```python
# fragment
--8<-- "guides/change-state/temporal-queries/002/domain.py:api"
```

Each endpoint returns status 404 when the order has no state at that version or time.
The `AwareDatetime` type makes FastAPI return 422 for a `timestamp` without a timezone,
and for one that it cannot parse. Send a `timestamp` such as `2026-03-31T23:59:59Z`. In a
query string, write the `+` of an offset as `%2B`. The endpoint converts the `timestamp`
to UTC.

## Find the cause of an error

- **`ObjectNotFoundError`**: Check the identifier, then the version or time you asked
  for. For a version past the end, the message gives the latest version.
- **`ValidationError`**: The past state breaks a field check or a `post` invariant.
  Check for a rule that you added after the event was stored.
- **`IncorrectUsageError`**: You passed both `at_version` and `as_of`, or you called
  `raise_()` or assigned a field on a past state.

The [`EventSourcedRepository.get` reference][protean.EventSourcedRepository.get] lists
every error.

---

!!! seealso "See also"
    **Concept overview:** [Event Sourcing](../../concepts/architecture/event-sourcing.md): How events, snapshots and past states fit together.

    **Related guides:**

    - [Event Upcasting](../consume-state/event-upcasting.md): Transform historical event schemas during replay.
    - [Retrieve Aggregates](./retrieve-aggregates.md): Standard aggregate querying with QuerySets.
    - [Snapshots](./snapshots.md): Load a long event stream faster.

    **Patterns:**

    - [Temporal Queries for Audit, Debugging, and Compliance](../../patterns/temporal-queries.md): Use past states in investigations and reports.
