# Using Priority Lanes

Here is how to enable priority lanes and route particular workloads through the backfill lane, so they do not interfere with production event processing.

For the conceptual overview (how priority lanes work, ordering guarantees, and when to use them) see [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md).

______________________________________________________________________

## Enable Priority Lanes

Add the `[server.priority_lanes]` section to your domain configuration:

```
# domain.toml
command_processing = "sync"

[server]
default_subscription_type = "stream"

[server.priority_lanes]
enabled = true
threshold = 0              # Priority < 0 goes to backfill
backfill_suffix = "backfill"
```

The command handlers run in the calling process (`command_processing = "sync"`). With `default_subscription_type = "stream"`, the engine reads commands from a broker stream. Asynchronous commands never reach that stream, so an asynchronous command is stored and never handled.

If you use environment overlays, you can enable lanes only in production:

```
# Development: disabled by default
[server.priority_lanes]
enabled = false

# Production: enabled
[production.server.priority_lanes]
enabled = true
threshold = 0
```

After changing the configuration, restart the Engine so it picks up the new settings. You should see log output confirming the backfill consumer group was created:

```
DEBUG: Initialized priority lanes for CustomerProjector:
       primary='crm::customer', backfill='crm::customer:backfill'
```

______________________________________________________________________

## Route Commands to the Backfill Lane

There are two ways to tag commands with a lower priority. Both cause events produced by those commands to be routed to the backfill stream instead of the primary stream.

### Context Manager

Wrap a block of `domain.process()` calls in `processing_priority()`. Every event produced inside the block is tagged with the specified priority:

```
from protean.utils.processing import Priority, processing_priority

def backfill_loyalty_tiers():
    with processing_priority(Priority.LOW):
        for record in records_to_process:
            domain.process(
                UpdateCustomer(
                    customer_id=record["id"],
                    loyalty_tier=record["tier"],
                )
            )
```

Use `Priority.LOW` for most batch jobs. Use `Priority.BULK` for the lowest priority work, such as mass imports. A projection rebuild with `domain.rebuild_projection()` reads the event store directly and does not go through the broker, so no priority applies to it.

Contexts can be nested, and the innermost one applies:

```
def process_nested(cmd1, cmd2, cmd3):
    with processing_priority(Priority.LOW):
        domain.process(cmd1)  # LOW

        with processing_priority(Priority.CRITICAL):
            domain.process(cmd2)  # CRITICAL

        domain.process(cmd3)  # LOW again
```

The earlier priority comes back when a context exits, even when the block raises.

### Explicit Parameter

Pass `priority` directly to a single `domain.process()` call:

```
from protean.utils.processing import Priority, processing_priority

def reindex_catalog():
    domain.process(
        ReindexProduct(product_id="SKU-001"),
        priority=Priority.BULK,
    )
```

The explicit parameter takes precedence over any active context manager:

```
def process_urgently(cmd):
    with processing_priority(Priority.LOW):
        # This command uses CRITICAL despite the LOW context
        domain.process(cmd, priority=Priority.CRITICAL)
```

______________________________________________________________________

## Verify That Routing Works

### Check Consumer Group Lag

Stream names are `<domain>::<stream category>`, so the `Customer` stream of the `CRM` domain is `crm::customer`. Watch the consumer groups on both streams:

```
# Primary -- lag should stay near 0
redis-cli XINFO GROUPS crm::customer

# Backfill -- lag grows during the batch, then drains
redis-cli XINFO GROUPS crm::customer:backfill
```

`lag` (Redis 7 and later) is the number of entries the group has not read yet. `pending` is the number it has read but not acknowledged. When both are `0` for every group on the backfill stream, every event published to it has been handled. `XLEN` does not tell you this: it counts every entry still stored in the stream, read or not.

Zero lag does not mean the batch succeeded. Outbox records may still be waiting to be published (see below). When a handler fails, the subscription retries the message up to its retry limit. When the last retry fails, the subscription moves the message to the dead-letter stream (`crm::customer:backfill:dlq`) and then acknowledges it. Treat the batch as done only when the outbox has no unpublished records and the dead-letter stream holds no batch events.

### Check Outbox Records

Verify that events are tagged with the expected priority:

```
SELECT message_id, priority, stream_name
FROM outbox
ORDER BY created_at DESC
LIMIT 10;
```

Batch events should have a negative priority value (e.g., `-50` for `Priority.LOW`).

______________________________________________________________________

## Troubleshooting

### Events are going to the primary stream instead of backfill

1. Verify `domain.toml` has `[server.priority_lanes] enabled = true`.
1. Verify the Engine was restarted after the config change.
1. Verify the script wraps calls in `with processing_priority(Priority.LOW):`.

### Backfill stream grows but never drains

1. Verify the Engine is running: `protean server --domain=src/my_domain`.
1. Check that the backfill consumer group exists:

```
redis-cli XINFO GROUPS crm::customer:backfill
```

If no groups are listed, restart the Engine. It creates the backfill consumer group during initialization.

### Deserialization errors on the backfill stream

Events may have been produced by a different version of the domain model. Check the dead letter queue:

```
redis-cli XRANGE crm::customer:backfill:dlq - + COUNT 5
```

If the events have an outdated schema, write an [upcaster](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md) to transform them to the current schema.

______________________________________________________________________

## Where to go next

- [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md): How priority lanes work, configuration options, and ordering guarantees.
- [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md): A complete worked example of migrating data without blocking production.
- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): How the outbox ensures reliable message delivery.
- [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): The Observatory dashboard for monitoring message flow.
