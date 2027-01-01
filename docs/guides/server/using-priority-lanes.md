# Using Priority Lanes

Here is how to enable priority lanes and route particular workloads through
the backfill lane, so they do not interfere with production event
processing.

For the conceptual overview (how priority lanes work, ordering guarantees, and
when to use them) see [Priority
Lanes](../../concepts/async-processing/priority-lanes.md).

---

## Enable Priority Lanes

Add the `[server.priority_lanes]` section to your domain configuration:

```toml
# domain.toml
command_processing = "sync"

[server]
default_subscription_type = "stream"

[server.priority_lanes]
enabled = true
threshold = 0              # Priority < 0 goes to backfill
backfill_suffix = "backfill"
```

The command handlers run in the calling process (`command_processing =
"sync"`), and the lanes route the events they raise. With `command_processing =
"async"`, the engine reads the commands from the broker, and the lanes route
the commands too.

The outbox needs a database that outlives the script. The script writes each
event and its priority to the outbox, and the Engine publishes the event from
another process. An asynchronous command also goes through the outbox when its
stream category uses a stream subscription. An in-memory database loses the
outbox when the script exits:

- **Events of a state-based aggregate**: The Engine never publishes them.
- **Asynchronous commands in the outbox**: The Engine never receives them.
- **Events of an event-sourced aggregate**: The Engine
  [rebuilds the missing outbox rows](./outbox.md#recover-from-a-crash-reconciliation)
  once, at startup, when the event store outlives the script. A rebuilt row has
  priority `0`, so with `threshold = 0` the event goes to the primary stream.
  An event that was already published can be published again.

The startup scan reads the newest 1,000 messages of the event store, and stored
commands count toward that limit. It covers only aggregates on the `default`
provider. For a larger batch or another provider, move the outbox to a durable
database. Then run
[`protean outbox reconcile`](../../reference/cli/data/outbox.md#protean-outbox-reconcile)
with a `--limit` that covers the batch. Name another provider with `--provider`.
Run it before the batch is older than the shorter of `published_retention_hours`
and `abandoned_retention_hours` in
[`[outbox.cleanup]`](../../reference/configuration/index.md#outbox). The startup
scan and the command both skip older events, whatever the `--limit`.

[Create the outbox table](./outbox.md#create-the-outbox-table) in the durable
database before you run a batch.

If you use environment overlays, you can enable lanes only in production:

```toml
# Development: disabled by default
[server.priority_lanes]
enabled = false

# Production: enabled
[production.server.priority_lanes]
enabled = true
threshold = 0
```

After changing the configuration, restart the Engine so it picks up the new
settings. You should see log output confirming the backfill consumer group was
created:

```
DEBUG: Initialized priority lanes for CustomerProjector:
       primary='crm::customer', backfill='crm::customer:backfill'
```

---

## Route Commands to the Backfill Lane

There are two ways to tag commands with a lower priority. Both cause events
produced by those commands to be routed to the backfill stream instead of the
primary stream.

### Context Manager

Wrap a block of `domain.process()` calls in `processing_priority()`. Every
event produced inside the block is tagged with the specified priority:

```python
--8<-- "guides/server/using-priority-lanes/001/domain.py:import"

--8<-- "guides/server/using-priority-lanes/001/domain.py:update_customer"
--8<-- "guides/server/using-priority-lanes/001/domain.py:context_manager"
```

Use `Priority.LOW` for most batch jobs. Use `Priority.BULK` for the lowest
priority work, such as mass imports. A projection rebuild with
`domain.rebuild_projection()` reads the event store directly and does not go
through the broker, so no priority applies to it.

Contexts can be nested, and the innermost one applies:

```python
--8<-- "guides/server/using-priority-lanes/001/domain.py:nested"
```

The earlier priority comes back when a context exits, even when the block
raises.

### Explicit Parameter

Pass `priority` directly to a single `domain.process()` call:

```python
--8<-- "guides/server/using-priority-lanes/001/domain.py:import"

--8<-- "guides/server/using-priority-lanes/001/domain.py:reindex_product"
--8<-- "guides/server/using-priority-lanes/001/domain.py:explicit"
```

The explicit parameter takes precedence over any active context manager:

```python
--8<-- "guides/server/using-priority-lanes/001/domain.py:override"
```

---

## Verify That Routing Works

### Check Consumer Group Lag

Stream names are `<domain>::<stream category>`, so the `Customer` stream of
the `CRM` domain is `crm::customer`. Watch the consumer groups on both
streams:

```bash
# Primary -- lag should stay near 0
redis-cli XINFO GROUPS crm::customer

# Backfill -- lag grows during the batch, then drains
redis-cli XINFO GROUPS crm::customer:backfill
```

`lag` (Redis 7 and later) is the number of entries the group has not read
yet. `pending` is the number it has read but not acknowledged. When both are
`0` for every group on the backfill stream, every event published to it has
been handled. `XLEN` does not tell you this: it counts every entry still
stored in the stream, read or not.

[`protean subscriptions status`](../../reference/cli/runtime/subscriptions.md)
shows the lag of each handler on the primary stream only. The lag in its
`OutboxProcessor` row counts the outbox messages with the status `pending` or
`processing`.

Zero lag does not mean the batch succeeded. Outbox records may still be waiting
to be published (see below). When a handler fails, the subscription retries the
message up to its retry limit. When the last retry fails, the subscription
moves the message to the dead-letter stream (`crm::customer:backfill:dlq`) and
then acknowledges it. Treat the batch as done only when the outbox has no
unpublished records and the dead-letter stream holds no batch events.

### Check Outbox Records

Verify that events are tagged with the expected priority:

```sql
SELECT message_id, priority, stream_name
FROM outbox
ORDER BY created_at DESC
LIMIT 10;
```

Batch events should have a negative priority value (e.g., `-50` for
`Priority.LOW`).

---

## Troubleshooting

### Events are going to the primary stream instead of backfill

1. Verify `domain.toml` has `[server.priority_lanes] enabled = true`.
2. Verify the Engine was restarted after the config change.
3. Verify the script wraps calls in
   `with processing_priority(Priority.LOW):`.
4. Verify that the outbox is in a database that outlives the script. After an
   in-memory outbox is lost, an event that the Engine rebuilds for an
   event-sourced aggregate goes to the primary stream.
   [Enable Priority Lanes](#enable-priority-lanes) lists which events it
   rebuilds.

### Events reach neither stream

1. Verify the Engine is running: `protean server --domain=src/my_domain`.
2. Verify that the outbox is in a database that outlives the script. After an
   in-memory outbox is lost, the events of a state-based aggregate are never
   published.
3. For an event-sourced aggregate, move the outbox to a durable database and
   restart the Engine. The Engine looks for missing outbox rows only at startup.
4. If events are still missing, run `protean outbox reconcile` with a higher
   `--limit`. The command reads the event store, so it cannot recover events
   from an event store that was lost too.
   It also skips events older than the shorter of `published_retention_hours`
   and `abandoned_retention_hours`, and a higher `--limit` does not change that.

### Backfill stream grows but never drains

1. Verify the Engine is running: `protean server --domain=src/my_domain`.
2. Check that the backfill consumer group exists:

```bash
redis-cli XINFO GROUPS crm::customer:backfill
```

If no groups are listed, restart the Engine. It creates the backfill consumer
group during initialization.

### Deserialization errors on the backfill stream

Events may have been produced by a different version of the domain model. Check
the dead letter queue:

```bash
redis-cli XRANGE crm::customer:backfill:dlq - + COUNT 5
```

If the events have an outdated schema, write an
[upcaster](../consume-state/event-upcasting.md) to transform them to the
current schema.

---

## Where to go next

- [Priority Lanes](../../concepts/async-processing/priority-lanes.md): How
  priority lanes work, configuration options, and ordering guarantees.
- [Running Data Migrations with Priority Lanes](../../patterns/running-data-migrations-with-priority-lanes.md):
  A complete worked example of migrating data without blocking production.
- [Outbox Pattern](../../concepts/async-processing/outbox.md): How the outbox
  ensures reliable message delivery.
- [Observability](../../reference/server/observability.md): The Observatory
  dashboard for monitoring message flow.
