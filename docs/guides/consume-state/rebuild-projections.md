# Rebuild a Projection

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

A rebuild empties a projection and replays the stored events through its
projectors. Run one after you change a projection's fields or its projector. See
[Treat Projection Rebuilds as a Deployment Strategy](../../patterns/projection-rebuilds-as-deployment.md)
for the reasons to rebuild a projection and to test the rebuild in staging.

---

## Rebuild after a schema change

When you add, rename, or remove fields on a projection, deploy the updated
projector and then rebuild.

The examples use this `Order` aggregate. Its `OrderPlaced` event already
carries the subtotal, tax, and shipping:

```python
--8<-- "guides/consume-state/rebuild-projections/001/domain.py:model"
```

The original projection holds only the total:

```python
--8<-- "guides/consume-state/rebuild-projections/001/domain.py:before"
```

Add the new fields to the projection:

```python
--8<-- "guides/consume-state/rebuild-projections/002/domain.py:after"
```

Update the projector to populate them:

```python
--8<-- "guides/consume-state/rebuild-projections/002/domain.py:projector"
```

A rebuild replaces rows and never changes the table. On a SQL database, write a
migration on the dev box and commit it with the code:

```bash
--8<-- "guides/consume-state/rebuild-projections/commands.sh:migrate"
```

See [Run Schema Migrations](../compose-a-domain/schema-migrations.md) to create
the migrations folder and review the migration. Before you rename or remove a
field, read
[Keep the schema compatible with the running code](../compose-a-domain/schema-migrations.md#keep-the-schema-compatible-with-the-running-code).

Stop the server and deploy the code. Then apply the migration:

```bash
--8<-- "guides/consume-state/rebuild-projections/commands.sh:upgrade"
```

!!! warning "Apply the migration before the rebuild"
    Without the new columns, the rebuild empties the projection and skips every
    event. `protean projection rebuild` still exits with code 0.

Rebuild the projection from the command line:

```bash
--8<-- "guides/consume-state/rebuild-projections/commands.sh:rebuild"
```

Or rebuild it from a script:

```python
--8<-- "guides/consume-state/rebuild-projections/002/domain.py:rebuild"
```

When the rebuild finishes, start the server. The server delivers the events that
were written while it was stopped, and the rebuild has already replayed them.
That is why the `OrderPlaced` handler skips an order whose row already exists. A
second insert would fail with a uniqueness error.

!!! note "Rebuild is idempotent"
    `rebuild_projection()` truncates existing data before replaying. Running it
    twice produces the same result. There is no need to "undo" a failed rebuild. Fix
    the cause and rebuild again.

---

## Rebuild without downtime

A rebuild in place leaves the projection empty or incomplete until it finishes.
For a projection that serves live traffic, such as an API endpoint backed by
`OrderSummary`, build a second projection beside it and then switch the readers.
This is a blue-green deployment.

### Deploy a new projection class with a different table name

Keep the old `OrderSummary` running. Deploy a new class alongside it. Its
database model sets `schema_name`, which names the new table:

```python
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:blue_green"
```

The rebuild needs the `order_summary_v2` table. On a SQL database, write and
apply a migration with the two `protean db` commands from
[Rebuild after a schema change](#rebuild-after-a-schema-change). The migration
creates the new table and leaves `order_summary` unchanged.

### Deploy a projector for the new projection

```python
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:v2_projector"
```

A rebuild does not move the new projector's subscription position. When the
Engine first runs the new projector, it starts at the beginning of the event
store and delivers the events the rebuild already replayed. That is why the
`OrderPlaced` handler skips an order whose row already exists. A handler that
inserts without that check fails on the second delivery with a uniqueness error.

!!! warning "Keep both projectors running during the transition"
    While both projections are live, both projectors must be processing events.
    Once the rebuild finishes and the Engine runs again, new events must be
    applied to both the old and new projections. The Engine handles this
    automatically since both projectors are registered in the domain.

### Rebuild the new projection in the background

Once the new table exists, stop the Engine for the rebuild, or rebuild before
the Engine starts with the new projector:

```python
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:rebuild_v2"
```

During the rebuild, the old `OrderSummary` continues serving traffic. The new
`order_summary_v2` table fills from the event store.

A rebuild empties the projection's table, reads the events, and then replays
them. The Engine may write a row for the same projection during the rebuild,
from an event the rebuild did not read. The rebuild can then erase that row.
That is why `protean projection rebuild` asks you to stop the server first.
Reads do not go through the Engine, so the old projection keeps answering
queries. Its updates wait until you start the Engine after the rebuild.

### Switch the traffic

Once the rebuild completes and you have verified the data, update the API or
query layer to read from `OrderSummaryV2` instead of `OrderSummary`. This can
be a feature flag, a configuration change, or a code deployment.

```python
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:api_before"
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:api_after"
```

### Remove the old projection

After you confirm the switch is stable, remove the old `OrderSummary` class and
its projector. Then drop the `order_summary` table. Optionally rename
`OrderSummaryV2` to `OrderSummary`. Keep `schema_name="order_summary_v2"` on
its database model to preserve the table name.

---

## Check the rebuild result

`rebuild_projection()` returns a `RebuildResult`, which reports what the rebuild
processed:

```python
--8<-- "guides/consume-state/rebuild-projections/003/domain.py:monitor"
```

Check `events_skipped` first. The rebuild skips an event in two cases:

- **Failed conversion:** The rebuild cannot turn the stored message into an
  event. The type may no longer be registered, the stored payload may not fit
  the current fields, or an upcaster may have raised an exception. Expect this
  case for an event type you removed without an upcaster.
- **Failed handler:** A projector handler raised an exception. The usual cause
  is a bug in the projector.

!!! tip "Log skipped events"
    `rebuild_projection()` logs each skipped event with its global position. It
    logs a failed conversion at `ERROR` level, with the traceback. A failed
    handler gets the same record, unless the handler raised
    `ConfigurationError`. The rebuild logs that error at `WARNING` level, with
    the event type. Review these logs after every rebuild.

---

## Keep a large rebuild away from production traffic

A rebuild does not go through the broker. `rebuild_projection()` reads events
from the event store and calls the projector's handlers in the same process.
It writes no outbox rows and publishes nothing to a broker stream, so it never
sits in the queue ahead of production events. For the same reason,
`processing_priority()` and priority lanes have no effect on a rebuild.

The load a large rebuild adds falls on the event store and on the projection's
database. To keep it away from production:

- **Use a separate process:** Run `protean projection rebuild` or a script like
  the ones above in its own process. Do not run it in a web worker.
- **Use a new table:** Rebuild into a new `schema_name` with the steps in
  [Rebuild without downtime](#rebuild-without-downtime), so readers never see a
  half-built table.
- **Set the batch size:** Use `batch_size` to set how many events each round trip
  to the event store reads:
  `domain.rebuild_projection(OrderSummaryV2, batch_size=200)`. It does not lower
  the total. The rebuild still reads every event in the projector's stream
  categories and holds them in memory before it replays them.

Priority lanes help when a backfill sends commands through `domain.process()`,
because those commands raise events that go through the outbox and the broker.
See [Running Data Migrations with Priority
Lanes](../../patterns/running-data-migrations-with-priority-lanes.md).
