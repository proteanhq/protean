# Using the Outbox

The outbox pattern guarantees that domain events are published to your message broker if (and only if) the transaction that produced them committed. Without it, a broker outage after a successful database commit would silently drop the event; with it, the event stays in the outbox table until the broker can accept it.

Here is how to enable the outbox, confirm it is working, and tune its retry and cleanup behaviour. For the end-to-end sequence, lifecycle states, and rationale, see [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md).

## Enable the outbox

The outbox is activated by setting the default subscription type to `stream`. The `OutboxProcessor` then starts automatically inside the Engine:

```
# domain.toml
[server]
default_subscription_type = "stream"

[outbox]
broker = "default"          # Which configured broker to publish to
messages_per_tick = 10      # Batch size per cycle
tick_interval = 1           # Seconds between cycles

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"
```

You also need a database provider that can hold the outbox table. Any relational provider works (PostgreSQL, SQLite, MSSQL). The `memory` provider keeps outbox rows in the memory of the process that wrote them. A separate `protean server` process never sees those rows, and a restart loses them.

Event store subscriptions don't use the outbox

The outbox pattern is for `stream` subscriptions. If your server runs on `event_store` subscriptions, events flow through the event store's own durable log instead. Setting `default_subscription_type = "event_store"` with `enable_outbox = true` is a configuration error and fails fast at startup.

______________________________________________________________________

## Create the outbox table

Before the server starts, create the outbox table alongside your other tables:

```
# Creates all tables (aggregates, entities, projections, outbox)
$ protean db setup --domain=my_domain
```

If you're adding the outbox to an existing application, set `default_subscription_type = "stream"` first, then run `protean db setup` again. It creates every missing table, the outbox table included, and leaves the existing tables untouched. With the outbox off, it creates no outbox table and raises no error. On a database under schema migrations, run `protean db migrate` and `protean db upgrade` instead.

The server refuses to start when a managed provider's outbox table is missing. It raises a `ConfigurationError` that names the provider:

```
ConfigurationError: Outbox table not found for provider 'default'. Run
'protean db setup' to create it, or 'protean db migrate' and 'protean db
upgrade' on a database under migrations.
```

On a database under schema migrations, the outbox table is part of the provider's tables when the outbox is enabled, so `protean db migrate` and `protean db upgrade` create it. See [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md).

Multiple database providers produce one outbox per provider. Each provider owns its own outbox table. The Engine runs an `OutboxProcessor` only for a managed provider that an aggregate is stored in, since no other provider receives outbox rows. If a provider's outbox still holds unpublished rows after the last aggregate on it moved elsewhere, the Engine logs an `engine.outbox_rows_without_processor` warning at startup. If the Engine cannot count those rows, it logs `engine.outbox_leftover_probe_failed` and starts anyway.

The outbox table ships with the indexes the processor needs, created automatically by the commands above: a partial index on the active set (`status`, `priority`, `created_at`, `sequence_number`) for the polling query, a composite unique index on (`message_id`, `target_broker`) for idempotency, an index on `correlation_id`, and `ix_outbox_hold_back` on (`target_broker`, `stream_category`, `partition_key`, `status`) for the check that holds a partition key's later rows. The unique index is composite because Protean dual-writes a single event once per target broker (the internal broker plus every external broker). All those rows share one `message_id` and differ only by `target_broker`, so `message_id` is not unique on its own across those per-broker rows. The framework always writes a non-NULL `target_broker`, so the composite index still enforces one outbox row per (`message_id`, broker), including in single-broker configurations. The outbox indexes are declared as [index declarations](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) on the framework's `Outbox` aggregate, so on a large, long-running outbox the polling and cleanup paths stay fast without any manual tuning.

______________________________________________________________________

## Verify the outbox is running

Start the server:

```
$ protean server --domain=my_domain
```

Most of the outbox events log at `DEBUG`. Start the server with debug logging to see them:

```
$ protean --log-level DEBUG server --domain=my_domain
```

Look for the processor boot line in the logs:

```
[debug    ] engine.creating_outbox_processor [protean.server.engine] processor=outbox-processor-default-to-default
```

Then raise an event through your normal domain flow. The processor logs each batch it claims, each message it publishes and a summary of the batch:

```
[debug    ] outbox.batch_fetched           [protean.server.outbox_processor] count=1
[debug    ] outbox.broker_published        [protean.server.outbox_processor] broker_message_id=1766360113428-0 message_id=myapp::o
[debug    ] outbox.message_published       [protean.server.outbox_processor] message_id=myapp::o stream=myapp::order-order-1
[info     ] outbox.batch_completed         [protean.server.outbox_processor] failed=0 released=0 successful=1 total=1
```

Each line also starts with a timestamp, and `message_id` holds the first eight characters of the message ID. The [outbox events table](https://docs.proteanhq.com/dev/reference/logging/#proteanserveroutbox_processor) lists the events the processor logs.

If no `outbox.batch_completed` lines appear, check that:

- The outbox table exists. With `default_subscription_type = "stream"` set, run `protean db setup` again to create it, or `protean db migrate` and `protean db upgrade` on a database under schema migrations. `protean db setup` creates every missing table and leaves existing tables untouched.
- A broker is configured and reachable.
- The aggregate that raised the event was persisted through a repository (the outbox row is written in the same transaction as the aggregate).

______________________________________________________________________

## Configure retries

Failed publish attempts retry with exponential backoff and jitter. Tune the defaults when a broker is slower to recover than the default schedule, or when some messages are important enough to justify more attempts:

```
[outbox.retry]
max_attempts = 3           # Give up after this many failed publishes
base_delay_seconds = 60    # First retry after 60s
max_backoff_seconds = 3600 # Cap exponential backoff at 1 hour
backoff_multiplier = 2     # Double the delay each retry
jitter = true              # Randomize each delay
jitter_factor = 0.25       # By ±25%
```

With defaults (3 attempts, 60s base, 2× multiplier), a failed message is retried at roughly 60s, 120s, and 240s before being marked as `ABANDONED`.

Keep `jitter = true` in production. It prevents a broker recovery from triggering a thundering herd of simultaneous retries across workers.

______________________________________________________________________

## Configure cleanup

Every outbox processor runs cleanup, and no setting turns it off. Cleanup removes published, abandoned and discarded messages older than their retention window:

```
[outbox.cleanup]
published_retention_hours = 168   # Keep published messages 7 days
abandoned_retention_hours = 720   # Keep abandoned and discarded messages 30 days
cleanup_interval_ticks = 86400    # Ticks between cleanup runs, capped at 10000
batch_size = 5000                 # Rows deleted per bounded batch
```

The processor counts the interval in ticks, and it uses at most 10000 ticks whatever `cleanup_interval_ticks` says. With the default `tick_interval` of 0.01 seconds, cleanup runs about every 100 seconds. With `tick_interval = 1`, as in the example at the top of this page, it runs about every 10000 seconds. It runs less often when batches take time to publish or when `max_tick_interval` lets an idle processor tick more slowly.

Cleanup never deletes an abandoned row that has a partition key. That row holds its key's later rows (see [A partitioned key can halt](#a-partitioned-key-can-halt)), and deleting it would let them publish out of order. A discarded row no longer holds its key, so it is deleted `abandoned_retention_hours` after it was discarded, partition key or not.

Tune the `[outbox.cleanup]` retention settings with two trade-offs in mind:

- **Shorter `published_retention_hours`** = less storage, less audit trail. 24 hours is fine if you don't need cross-system replay.
- **Longer `abandoned_retention_hours`** = more time to investigate chronic failures before the evidence disappears. 30+ days is reasonable while a system is stabilizing.

Cleanup deletes in bounded batches of `batch_size` rows rather than one large `DELETE`, so a backlog of millions of rows is cleared without holding a long lock or bloating the transaction log. When you run cleanup standalone (a cron job calling `cleanup_old_messages()`), each batch commits before the next begins. Lower `batch_size` for gentler load on a busy table; raise it for fewer round trips on a quiet one.

______________________________________________________________________

## Reduce idle polling

By default the processor polls every `tick_interval` seconds whether or not there is work, which keeps a quiet outbox under constant low-level load. Set `max_tick_interval` to let an idle processor back off:

```
[outbox]
tick_interval = 1          # Base interval between polls
max_tick_interval = 30     # Back off to at most 30s when idle
```

Each empty poll doubles the wait (1s, 2s, 4s, and so on up to 30s); the first non-empty batch resets it to the base `tick_interval`. The backoff cuts wasted queries on a mostly idle deployment without adding latency under load, since a pending message returns polling to the base `tick_interval` on the next tick.

Backoff is disabled by default: omit `max_tick_interval` (or set it to a value at or below `tick_interval`) and the processor polls at a constant `tick_interval`. Set it above `tick_interval` to enable the backoff.

______________________________________________________________________

## Investigate abandoned messages

Messages that exhaust `max_attempts` move to the `ABANDONED` state and stop retrying. They do **not** route to a DLQ. The outbox table itself is durable storage.

**The CLI**: `protean outbox halted` lists the partition keys an abandoned row halts, with the row's id, its last error and the number of rows waiting behind it. `protean outbox retry <id>` sends a failed or abandoned row back to `pending`, and `protean outbox discard <id> --reason "..."` skips it for good. See [A partitioned key can halt](#a-partitioned-key-can-halt) and the [`protean outbox` reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md).

```
protean outbox halted --domain=my_domain
protean outbox retry 6f1c2a9e-... --domain=my_domain
protean outbox discard 6f1c2a9e-... --reason "payload rejected by the broker" --domain=my_domain
```

**Observatory**, the `/api/outbox` endpoint reports per-domain outbox status including counts by state. See [Observatory Dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/#endpoints).

**A shell session**, query the outbox repository directly. Each database provider has its own outbox repository, looked up by the provider's name. Protean has no public method for this lookup yet, so the example calls the internal `_get_outbox_repo()`, which may change between releases. `find_abandoned()` returns the 50 most recently processed rows unless you pass a larger `limit`. `limit=None` does not lift the cap: it still returns at most 100 rows, the outbox's default query limit.

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.fields import Float, Identifier

domain = Domain(
    name="Shop",
    config={"server": {"default_subscription_type": "stream"}},
)
def print_abandoned():
    with domain.domain_context():
        repo = domain._get_outbox_repo("default")
        for msg in repo.find_abandoned(limit=500):
            print(msg.id, msg.stream_name, msg.last_error)
```

**The database**: abandoned rows can also be inspected with regular SQL. Prefer `protean outbox retry` and `discard` for changing them, because those commands refuse two kinds of row: a row that is not failed or abandoned, and a row that changes while the command runs, because a worker claims it, an attempt fails, another operator retries or discards it, or the row is deleted.

### A partitioned key can halt

When a handler category declares [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md), each outbox row carries a partition key. The processor publishes a key's rows in commit order. A row is claimed only when every earlier row of its key has been published or discarded, or is claimed in the same batch. Rows are grouped by target broker, stream category, partition key and [priority lane](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md), so each group keeps its own order.

An earlier row holds the later ones while it is pending, in flight, failed or abandoned:

- A **failed** row holds its key until its retry is due and it publishes. If it runs out of retries, it becomes abandoned.
- An **abandoned** row halts its key. None of the key's later rows publish until you release it. `protean outbox halted` lists the halted keys. Then either run `protean outbox retry <id>`, which sends the row back to `pending` with its retry count at zero, or run `protean outbox discard <id> --reason "..."`, which drops its event for that broker. A discarded row stays in the table with the `discarded` status and your reason in `last_error`, as a record of what was skipped. Do not delete the row: when its event belongs to an event-sourced aggregate, reconciliation at server start can rebuild it as `pending`, and it would then publish after the key's later rows.
- When a row fails in the middle of a batch, the processor puts the later rows of its group (same key, stream and lane) from that batch back to `pending` without publishing them. Their retry counts do not change.

Other keys, rows without a partition key, and the other priority lane keep publishing while a key is halted.

______________________________________________________________________

## Run with multiple workers

When the server runs with `--workers N`, every worker runs its own `OutboxProcessor`. They don't collide. Each worker claims a batch of rows atomically, and only one worker can win each row. A row is eligible when it has retries left and one of these holds:

- It is `pending` or `failed`, and its `next_retry_at` is empty or has passed.
- It is `processing` and its lock has expired.

A row with a partition key also waits for the earlier rows of its key (see [A partitioned key can halt](#a-partitioned-key-can-halt)).

The claim sets each row to `processing` and locks it for 5 minutes. If a worker crashes mid-publish, its lock expires and the row becomes eligible again.

To scale the outbox throughput, increase `messages_per_tick` or the worker count. Lowering `tick_interval` increases database load without increasing throughput.

See [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md) for the supervisor configuration and [Outbox Pattern: Multi-Worker Support](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#multi-worker-support) for the locking details.

______________________________________________________________________

## Recover from a crash: reconciliation

The commit sequence appends events to the event store *before* it commits the relational transaction that carries aggregate state and the outbox rows. The event store is the durable anchor (see [ADR-0015](https://docs.proteanhq.com/dev/adr/0015-event-store-append-as-durable-anchor/index.md)). Appending first prevents the corrupting failure where the event store could be left missing a committed event, but it leaves a narrow window. If the process dies between the append and the relational commit, the event is durable in the store while its outbox row never committed, so the event would never be published. A `sql` event store that shares the `default` database writes the events in the transaction on `default`. An aggregate whose state and outbox rows are also on `default` has no such window. The Unit of Work commits `default` before any other database, so an aggregate or outbox on another database keeps the window.

Reconciliation repairs that window for event-sourced aggregates by re-deriving the missing outbox rows directly from the event store. It does not repair state-based aggregates' events (see below). It runs two ways:

**Automatically on server startup.** Every `protean server` boot runs a one-time sweep before subscriptions start, so an event-sourced aggregate's lost row is rebuilt on restart with no operator action:

```
$ protean server --domain=my_domain
```

The sweep reads nothing when no event-sourced aggregate is on the provider. Otherwise the sweep reads the newest 1,000 messages. For each event among them from an event-sourced aggregate, the sweep rebuilds the outbox row when that row is missing. This covers a row lost behind a later commit by another process in the same domain. The sweep never blocks boot (a failure is logged and startup continues). It is safe under `--workers N`, because the composite unique index on (`message_id`, `target_broker`) makes concurrent sweeps idempotent. A sweep is also safe while a command is committing. If the sweep writes a row before the command saves it, the command keeps the sweep's row, skips its own copy and commits. SQLite and Elasticsearch have exceptions, listed in the [`protean outbox reconcile`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) reference. The startup sweep covers only the `default` provider. Run the CLI with `--provider` for aggregates on other providers.

**On demand with the CLI.** Run the same reconciliation yourself after a suspected crash, or from a cron job as a periodic safety net:

```
# Repair the default provider's outbox now
$ protean outbox reconcile --domain=my_domain

# Widen the scan window on a busy provider
$ protean outbox reconcile --provider=analytics --limit=5000 --domain=my_domain
```

```
Reconciled 2 outbox row(s) from the event store.
```

Reconciliation repairs only events raised by this domain's event-sourced aggregates on the given provider. For an event-sourced aggregate the event store holds the aggregate's state, so the event is the saved change. For a state-based aggregate the relational row is the state. On a transactional provider, that row commits or rolls back together with its outbox rows. So a state-based event with no outbox row has no saved change, and publishing the event would report a change that did not happen. Reconciliation skips every state-based event, whether or not the aggregate row exists. On a provider that keeps writes without a transaction, such as Elasticsearch, the aggregate row can be saved while its outbox row is lost. That change did happen, and its event stays unpublished.

Reconciliation never writes a row for these messages either: another domain's events in a shared event store, commands, process manager transition events, and events of aggregates on other providers.

An event counts as missing only when its internal-broker row is missing. For a missing `published` event, reconciliation rebuilds one row per broker in `[outbox].external_brokers`, so the event reaches external brokers again. The list is read from the current configuration, so it includes brokers added after the event was written. External rows lost on their own, while the internal row remains, are not rebuilt. If the event's `partition_key` can no longer be computed, every rebuilt row is saved as abandoned and the event is not sent.

Cleanup deletes delivered rows after `published_retention_hours`. After `abandoned_retention_hours` it deletes abandoned rows without a partition key and every discarded row. A deleted row looks the same as a row lost in a crash. So reconciliation skips events older than the shorter of the two retentions, which keeps a restart from sending old events again. An event lost in a crash and left unrepaired for longer than that is not repaired. The cutoff uses the current retentions. If you raise the shorter retention after cleanup ran with a lower value, the next sweep rebuilds the rows cleanup deleted in between, and those events are published again.

A rebuilt row is created when the sweep saves it, with priority 0. For a `sequential_by` key, the processor publishes the key's rows in the order they were created within one priority lane. So when both rows are in the same lane, the processor delivers an event rebuilt behind a later commit after that commit's events for the same key. When the later row is in the other lane, either one can be delivered first.

See the [`protean outbox reconcile` reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md) for options and output.

______________________________________________________________________

## Dispatch to external brokers

When events marked `published=True` need to reach partner systems or other bounded contexts, configure additional brokers in `[outbox].external_brokers`. Each published event creates one outbox row per broker, and each row is processed independently.

The full workflow (including envelope stripping for external consumers) is covered in [Dispatching Published Events to External Brokers](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md).

______________________________________________________________________

## Common errors

| Condition                                                                                         | Behavior                                                                                                                                                                                                                                                       |
| ------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError` at startup: "`enable_outbox` is True but subscription type is `event_store`" | You have the legacy `enable_outbox = true` flag set, but `default_subscription_type` is `event_store`. The outbox publishes to brokers; event-store subscriptions never read from brokers. Remove `enable_outbox` or switch the subscription type to `stream`. |
| No rows appear in the outbox after raising events                                                 | The aggregate was likely not persisted through a repository. The outbox write happens in the same transaction as the aggregate `add()`, direct model writes bypass it.                                                                                         |
| Messages stuck in `PROCESSING` long after worker restart                                          | A worker crashed while holding the lock. The default 5-minute `locked_until` expiry releases the row; no manual cleanup is required.                                                                                                                           |
| `ABANDONED` rows accumulating                                                                     | The publish to the broker is failing persistently. Inspect `last_error` on the row. The common causes are schema drift, missing broker streams, or downstream authentication failures.                                                                         |

______________________________________________________________________

## See also

- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): Sequence diagram, lifecycle states, retry mechanics, locking details.
- [Dispatching Published Events to External Brokers](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md): Routing events to partner systems.
- [Publishing Events to External Brokers](https://docs.proteanhq.com/dev/patterns/publishing-events-to-external-brokers/index.md): When and why to use external dispatch.
- [Subscription Types Reference](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): How StreamSubscription consumes outbox-published messages.
- [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md): Recovery for consumer-side failures (outbox is publisher-side).
- [`protean db setup` Reference](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-setup): CLI details.
- [`protean outbox reconcile` Reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md): Crash-window recovery from the event store.
- [ADR-0015: Event-Store Append as the Durable Anchor](https://docs.proteanhq.com/dev/adr/0015-event-store-append-as-durable-anchor/index.md): Why the append precedes the relational commit, and the reconciliation contract.
