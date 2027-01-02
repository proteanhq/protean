# Using the Outbox

The outbox pattern guarantees that domain events are published to your message broker if (and only if) the transaction that produced them committed. Without it, a broker outage after a successful database commit would silently drop the event; with it, the event stays in the outbox table until the broker can accept it.

Here is how to enable the outbox, confirm it is working, and tune its retry and cleanup behaviour. For the end-to-end sequence, lifecycle states, and rationale, see [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md).

## Enable the outbox

Set `enabled = true` under `[outbox]`. Set the default subscription type to `stream`, so that your handlers read what the outbox publishes:

```
# domain.toml
[server]
default_subscription_type = "stream"

[outbox]
enabled = true
broker = "default"          # Which configured broker to publish to
messages_per_tick = 10      # Batch size per cycle
tick_interval = 1           # Seconds between cycles

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"
```

The setting has these effects:

- **Writes**: Protean writes each event to an outbox table in the caller's transaction. It also writes each asynchronous command that the server reads from the broker. The outbox processor publishes the rows to the broker.
- **Cost**: Each managed database provider needs an outbox table. Each event adds one row, and one more row per external broker when the event is published. An outbox processor has to run, and the Engine starts it.

You also need a database provider that can hold the outbox table. Any relational provider works (PostgreSQL, SQLite, MSSQL). The `memory` provider keeps outbox rows in the memory of the process that wrote them. A separate `protean server` process never sees those rows, and a restart loses them.

## Use streams for some handlers only

An `event_store` subscription reads the event store and needs no outbox. To move one handler to the broker, keep the `event_store` default, turn the outbox on and set the type on that handler:

```
# domain.toml
[outbox]
enabled = true

[server.subscriptions.OrderEventHandler]
subscription_type = "stream"
```

The server then reads the other handlers' messages from the event store.

The command handlers of one stream category share one subscription. A section named after a command handler does not set the type of that subscription. Name the section after the stream category:

```
# domain.toml
[server.subscriptions."Commands:shop::order:command"]
subscription_type = "stream"
```

You can also set `subscription_type` on the first command handler registered for the category.

## Run stream handlers without an outbox

Set `enabled = false` when every stream handler runs under synchronous processing:

```
# domain.toml
event_processing = "sync"
command_processing = "sync"

[outbox]
enabled = false
```

Each handler then runs in the process that raises the event or submits the command. When `event_processing` or `command_processing` is `"async"`, `init()` raises `ConfigurationError` for each stream handler whose messages that setting covers. With no `enabled` line, `init()` raises for a stream handler in both modes, unless a [deprecated setting](https://docs.proteanhq.com/dev/reference/configuration/#outbox) turns the outbox on. [Stream handler without an outbox](https://docs.proteanhq.com/dev/reference/server/configuration/#stream-handler-without-an-outbox) shows the error.

Keep `enabled = false` in such a domain when you run a server. With `enabled = true` and `event_processing = "sync"`, each stream event handler, projector and process manager runs twice for one event: once in the calling process and once in the server.

______________________________________________________________________

## Create the outbox table

Before the server starts, create the outbox table alongside your other tables:

```
# Creates all tables (aggregates, entities, projections, outbox)
$ protean db setup --domain=my_domain
```

If you're adding the outbox to an existing application, set `enabled = true` under `[outbox]` first, then run `protean db setup` again. It creates every missing table, the outbox table included, and leaves the existing tables untouched. On a database under schema migrations, run `protean db migrate` and `protean db upgrade` instead.

With the outbox off, `protean db setup` creates no outbox table. It raises `ConfigurationError` when `init()` refuses a [stream handler without an outbox](https://docs.proteanhq.com/dev/reference/server/configuration/#stream-handler-without-an-outbox). Otherwise it reports success.

The server refuses to start when a managed provider's outbox table is missing. It raises a `ConfigurationError` that names the provider:

```
ConfigurationError: Outbox table not found for provider 'default'. Run
'protean db setup' to create it, or 'protean db migrate' and 'protean db
upgrade' on a database under migrations.
```

On a database under schema migrations, the outbox table is part of the provider's tables when the outbox is enabled, so `protean db migrate` and `protean db upgrade` create it. See [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md).

Each managed database provider that stores an aggregate has its own outbox table and its own processor. [How It Works](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#how-it-works) explains which providers get one. If a provider's outbox still holds unpublished rows after the last aggregate on it moved elsewhere, the Engine logs an `engine.outbox_rows_without_processor` warning at startup. If the Engine cannot count those rows, it logs `engine.outbox_leftover_probe_failed` and starts anyway.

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

- The outbox table exists. With `enabled = true` set under `[outbox]`, run `protean db setup` again to create it, or `protean db migrate` and `protean db upgrade` on a database under schema migrations. `protean db setup` creates every missing table and leaves existing tables untouched.
- A broker is configured and reachable.
- The aggregate that raised the event was persisted through a repository (the outbox row is written in the same transaction as the aggregate).

______________________________________________________________________

## Configure retries

The processor retries a failed publish with exponential backoff and jitter. Set your own schedule when your broker takes longer to recover than the default schedule allows, or when some messages are important enough to justify more attempts:

```
[outbox.retry]
max_attempts = 3           # Give up after this many failed publishes
base_delay_seconds = 60    # First retry about 60s after the failure
max_backoff_seconds = 3600 # Cap exponential backoff at 1 hour
backoff_multiplier = 2     # Double the delay each retry
jitter = true              # Randomize each delay
jitter_factor = 0.25       # By ±25%
```

`max_attempts` counts the first publish, so this example retries twice: about 60 seconds after the first failure and about 120 seconds after the second. The third failure marks the message `ABANDONED`. The [`[outbox.retry]` table](https://docs.proteanhq.com/dev/reference/configuration/#outbox) gives the default of each key and the formula for the wait.

Keep `jitter = true` in production. It prevents a broker recovery from triggering a thundering herd of simultaneous retries across workers.

______________________________________________________________________

## Configure cleanup

Every outbox processor runs cleanup, and no setting turns it off. Cleanup removes published, abandoned and discarded messages older than their retention window:

```
[outbox.cleanup]
published_retention_hours = 168   # Keep published messages 7 days
abandoned_retention_hours = 720   # Keep abandoned and discarded messages 30 days
cleanup_interval_ticks = 5000     # Ticks between cleanup runs
batch_size = 5000                 # Rows deleted per bounded batch
```

The processor counts the interval in ticks. With `tick_interval = 1`, as in the example at the top of this page, 5000 ticks take about 80 minutes. Cleanup runs less often when batches take time to publish or when `max_tick_interval` lets an idle processor tick more slowly. The [`[outbox.cleanup]` table](https://docs.proteanhq.com/dev/reference/configuration/#outbox) gives the default of each key and the longest interval the processor accepts.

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

Set `max_tick_interval` above a non-zero `tick_interval` to turn the backoff on. Without it, with a value at or below `tick_interval`, or with a `tick_interval` of `0`, the processor polls at a constant `tick_interval`.

______________________________________________________________________

## Investigate abandoned messages

Messages that exhaust `max_attempts` move to the `ABANDONED` state and stop retrying. They do **not** route to a DLQ. The outbox table itself is durable storage.

**The CLI**: `protean outbox halted` lists the partition keys an abandoned row halts, with the row's id, its last error and the number of rows waiting behind it. `protean outbox retry <id>` sends a failed or abandoned row back to `pending`, and `protean outbox discard <id> --reason "..."` skips it for good. See [A partitioned key can halt](#a-partitioned-key-can-halt) and the [`protean outbox` reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md).

```
protean outbox halted --domain=my_domain
protean outbox retry 6f1c2a9e-... --domain=my_domain
protean outbox discard 6f1c2a9e-... --reason "payload rejected by the broker" --domain=my_domain
```

**Observatory**: the `/api/outbox` endpoint reports per-domain outbox status including counts by state. See [Observatory Dashboard](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/#endpoints). Investigate when one of these numbers keeps rising:

- **Pending count**: Workers publish more slowly than your domain raises events, or the broker is slow or unreachable.
- **Failed count**: The broker returns transient errors, or a downstream schema has drifted.
- **Abandoned count**: A failure is chronic. Investigate it before cleanup removes the rows.

**A shell session**: query the outbox repository directly. Each database provider has its own outbox repository, looked up by the provider's name. Protean has no public method for this lookup yet, so the example calls the internal `_get_outbox_repo()`, which may change between releases. `find_abandoned()` returns the 50 most recently processed rows unless you pass a larger `limit`. `limit=None` does not lift the cap: it still returns at most 100 rows, the outbox's default query limit.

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
from protean.fields import auto, field

domain = Domain(
    name="Shop",
    config={
        "outbox": {"enabled": True},
        "server": {"default_subscription_type": "stream"},
    },
)
def print_abandoned():
    with domain.domain_context():
        repo = domain._get_outbox_repo("default")
        for msg in repo.find_abandoned(limit=500):
            print(msg.id, msg.stream_name, msg.last_error)
```

**The database**: abandoned rows can also be inspected with regular SQL. Prefer `protean outbox retry` and `discard` for changing them, because those commands refuse two kinds of row: a row that is not failed or abandoned, and a row that changes while the command runs, because a worker claims it, an attempt fails, another operator retries or discards it, or the row is deleted.

### A partitioned key can halt

When a handler category declares [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md), each outbox row carries a partition key, and the processor publishes a key's rows in commit order. An abandoned row halts its key: the key's later rows in the same stream category and priority lane, for the same broker, do not publish until you release it. [How the outbox keeps a key in order](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-outbox-keeps-a-key-in-order) gives the full rules, including what a failed row holds back.

`protean outbox halted` lists the halted keys. Release each one in one of two ways:

- **Retry**: `protean outbox retry <id>` sends the row back to `pending` with its retry count at zero.
- **Discard**: `protean outbox discard <id> --reason "..."` drops the row's event for that broker. The row stays in the table with the `discarded` status and your reason in `last_error`, as a record of what was skipped.

Do not delete the row. When its event belongs to an event-sourced aggregate, reconciliation at server start can rebuild it as `pending`, and it would then publish after the key's later rows.

______________________________________________________________________

## Run with multiple workers

When the server runs with `--workers N`, every worker runs its own `OutboxProcessor`. They don't collide. Each worker claims a batch of rows atomically, and only one worker can win each row. A row is eligible when it has retries left and one of these holds:

- It is `pending` or `failed`, and its `next_retry_at` is empty or has passed.
- It is `processing` and its lock has expired.

A row with a partition key also waits for the earlier rows of its key (see [A partitioned key can halt](#a-partitioned-key-can-halt)).

The claim sets each row to `processing` and locks it for a few minutes. If a worker crashes mid-publish, its lock expires and the row becomes eligible again.

To scale the outbox throughput, increase `messages_per_tick` or the worker count. Lowering `tick_interval` increases database load without increasing throughput.

See [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md) for the supervisor configuration and [Outbox Pattern: Multi-Worker Support](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#multi-worker-support) for the locking details.

______________________________________________________________________

## Recover from a crash: reconciliation

A crash between the append to the event store and the relational commit leaves an event stored with no outbox row, so the event never publishes. [The event store is the durable anchor](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#the-event-store-is-the-durable-anchor) explains this window and which domains have it.

Reconciliation repairs that window for event-sourced aggregates by re-deriving the missing outbox rows directly from the event store. It does not repair state-based aggregates' events (see below). It runs two ways:

**Automatically on server startup.** Every `protean server` boot runs a one-time sweep before subscriptions start, so an event-sourced aggregate's lost row is rebuilt on restart with no operator action:

```
$ protean server --domain=my_domain
```

The sweep reads nothing when no event-sourced aggregate is on the provider. Otherwise the sweep reads the most recent messages. For each event among them from an event-sourced aggregate, the sweep rebuilds the outbox row when that row is missing. This covers a row lost behind a later commit by another process in the same domain. The sweep never blocks boot (a failure is logged and startup continues). It is safe under `--workers N`, because the composite unique index on (`message_id`, `target_broker`) makes concurrent sweeps idempotent. A sweep is also safe while a command is committing. If the sweep writes a row before the command saves it, the command keeps the sweep's row, skips its own copy and commits. SQLite and Elasticsearch have exceptions, listed in the [`protean outbox reconcile`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) reference. The startup sweep covers only the `default` provider. Run the CLI with `--provider` for aggregates on other providers.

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

Choose `--limit` so the scan reaches back to the crash. Three limits decide what a run repairs, and the [`protean outbox reconcile` reference](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) gives the full rules for each:

- **Scope**: A run repairs events that event-sourced aggregates raised on the given provider. It skips a state-based aggregate's events.
- **Age**: A run skips events older than the shorter of the two `[outbox.cleanup]` retentions, because cleanup may have deleted their rows. Repair a crash before that time passes. If you raise the shorter retention, the next run can publish old events again.
- **Order**: A rebuilt row gets priority 0 and the time of the run. For a `sequential_by` key, an event rebuilt behind a later commit can be delivered after that commit's events.

______________________________________________________________________

## Dispatch to external brokers

When events marked `published=True` need to reach partner systems or other bounded contexts, configure additional brokers in `[outbox].external_brokers`. Each published event creates one outbox row per broker, and each row is processed independently.

The full workflow (including envelope stripping for external consumers) is covered in [Dispatching Published Events to External Brokers](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md).

______________________________________________________________________

## Common errors

| Condition                                                                                                              | Behavior                                                                                                                                                                                                                                                     |
| ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `ConfigurationError` at `init()`: "These handlers use a stream subscription, and `[outbox] enabled` is not set"        | Set `enabled = true` under `[outbox]`. In a domain with synchronous processing, `enabled = false` also works. See [Run stream handlers without an outbox](#run-stream-handlers-without-an-outbox).                                                           |
| `ConfigurationError` at `init()`: "`[outbox] enabled = true` turns the outbox on, and nothing reads what it publishes" | No handler uses a stream subscription, and `external_brokers` lists no configured broker. Set `enabled = false`, or give the outbox a reader.                                                                                                                |
| `ConfigurationError` from `domain.process()`: "cannot be processed asynchronously"                                     | A stream subscription reads the command's stream category and the outbox is off. Protean did not store the command. Set `enabled = true` under `[outbox]`. When the command's handler is registered in the calling process, `asynchronous=False` also works. |
| No rows appear in the outbox after raising events                                                                      | The aggregate was likely not persisted through a repository. The outbox write happens in the same transaction as the aggregate `add()`, direct model writes bypass it.                                                                                       |
| Messages stuck in `PROCESSING` long after worker restart                                                               | A worker crashed while holding the lock. The row is released a few minutes after the claim, when `locked_until` passes. No manual cleanup is required.                                                                                                       |
| `ABANDONED` rows accumulating                                                                                          | The publish to the broker is failing persistently. Inspect `last_error` on the row. The common causes are schema drift, missing broker streams, or downstream authentication failures.                                                                       |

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
