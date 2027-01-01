# Projectors

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to write the class that fills a [projection](./projections.md) from events. To
learn how events reach a projector, and how it differs from an event handler, see
[Projectors](../../concepts/building-blocks/projectors.md).

## Define a projector {#defining-a-projector}

Subclass `Projector`, and name the projection in `projector_for`. Name the aggregates that
raise the events in `aggregates`:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/002/domain.py:elements"
    ```

```python hl_lines="1-5 8 24"
--8<-- "guides/consume-state/002/domain.py:inventory_projector"
```

Write one method for each event, and decorate it with `@on`. In the method, load or create
the record, and save it with `add()`. For a projection in a cache,
[write through the cache](./projections.md#write-a-record).

The [`Projector` reference][protean.Projector] lists every class keyword.

## Fill two projections from one event

Write one projector for each projection. Each one can handle the same event:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/001/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/001/domain.py:projectors"
```

## Read events from several aggregates

List every aggregate in `aggregates`:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/002/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/002/domain.py:cross_aggregate"
```

To name the streams instead, set `stream_categories`. Take each name from
`meta_.stream_category`, so that it stays correct when an aggregate sets its own category:

```python
--8<-- "guides/consume-state/projectors/002/domain.py:stream_categories"
```

When you set both, `stream_categories` replaces the streams of `aggregates`.

## Make the projector safe to run twice {#idempotency}

The same event can reach a projector more than once. Look for the record before you create
it, and set each value to what the event states:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/003/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/003/domain.py:projector"
```

### Skip an event that was already applied {#opting-into-built-in-deduplication}

When a method must add to a value, set `idempotent=True`. Protean then records each event
that a method applied, and skips the event when it arrives again:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/004/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/004/domain.py:projector"
```

1. Store the projection in a relational database. The option has no effect on a projection
   in a cache.
2. Create the table that holds the records. Run `protean db setup`, or `protean db migrate`
   and `protean db upgrade` on a database under
   [schema migrations](../compose-a-domain/schema-migrations.md). Do this before you deploy
   the projector, because the first event fails without the table.
3. Run [`protean idempotency cleanup`](../../reference/cli/data/idempotency.md) on a
   schedule to delete old records.

[Exactly-once effect](../../reference/guarantees.md#exactly-once-effect) states what the
option covers on each database, and what happens to messages that the method publishes.

## Retry transient failures {#transient-failure-retries}

Set `retries` to run a method again after a transient error. Two runs that create the same
record at the same time need one more setting. The second run fails with
`TransactionError`, and the retry of version conflicts does not cover that exception. Name
it in `retry_exceptions`:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/005/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/005/domain.py:projector"
```

`retry_exceptions` replaces the configured exceptions, so this projector retries
`TransactionError` only. To retry a dropped connection or a timeout too, add
`"builtins.ConnectionError"` and `"builtins.TimeoutError"` to the list.

The method must look for the record each time it runs, as this one does with
`get_or_none()`. The second run then finds the record and updates it.
[Look for the record before you create it](../../concepts/building-blocks/projectors.md#concurrent-creates)
explains this conflict.

[Transient retry](../server/error-handling.md#transient-retry) states which exceptions
Protean retries, what each attempt rolls back, and how to turn the retry on for the whole
domain.

## Handle events that arrive out of order {#event-ordering}

Save the time of the last event on the projection, and skip an event unless it is newer.
Skip a repeated `OrderCreated` when the record exists:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/006/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/006/domain.py:projector"
```

When `OrderShipped` arrives before `OrderCreated`, `get()` raises `ObjectNotFoundError`.
The subscription then delivers `OrderShipped` again, up to its retry limit.

To apply the events of one entity in order, set `sequential_by` to a field that every
handled event has, such as `sequential_by="product_id"`.
[Sequential processing](../../reference/server/sequential-by.md) states which brokers and
subscriptions support it.

## Handle an error {#error-handling}

Catch the errors you expect, such as `ObjectNotFoundError`. Log any other error and raise
it again, so that the server can retry the event:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/007/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/007/domain.py:projector"
```

## Delete a record {#handling-deletions}

Filter the repository's query, and call `delete()`. It returns the number of records it
deleted:

??? example "The elements this example uses"

    ```python
    --8<-- "guides/consume-state/projectors/008/domain.py:elements"
    ```

```python
--8<-- "guides/consume-state/projectors/008/domain.py:projector"
```

When the filter can match more records than the projection's `limit`, which is 100 by
default, call `.limit(None)` before `delete()`. Otherwise `delete()` removes only the
first records, up to the limit.

## Put the steps together {#complete-example}

Here two projectors fill two projections from one aggregate:

```python hl_lines="64-72 75-82 85-117 120-150"
--8<-- "guides/consume-state/002/domain.py:full"
```

## Test a projector {#testing-projectors}

To test one method, create an event and call the method with it:

```python
--8<-- "guides/consume-state/projectors/009/domain.py:unit"
```

To test the whole flow, save an aggregate that raises the event, and read the projection:

```python
--8<-- "guides/consume-state/projectors/009/domain.py:integration"
```

---

!!! seealso "See also"
    **Concept overviews:**

    - [Projections](../../concepts/building-blocks/projections.md): Read-optimized views in CQRS.
    - [Projectors](../../concepts/building-blocks/projectors.md): Specialized handlers that maintain projections.

    **Patterns:**

    - [Design Events for Consumers](../../patterns/design-events-for-consumers.md): Structuring events so projectors can build reliable read models.
    - [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md): Ensuring projectors handle replayed events correctly.
