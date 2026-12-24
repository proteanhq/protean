# Outbox Pattern

The outbox pattern ensures reliable message delivery by storing messages in the
same database transaction as your business data, then publishing them to the
message broker in a separate process. This guarantees that messages are never
lost, even if the broker is temporarily unavailable.

## Why Use the Outbox Pattern?

Without the outbox pattern, there's a risk of data inconsistency:

```mermaid
sequenceDiagram
    participant App as Application
    participant DB as Database
    participant Broker as Message Broker

    App->>DB: 1. Save order
    DB-->>App: Success
    App->>Broker: 2. Publish OrderCreated
    Note over Broker: Broker is down!
    Broker--xApp: Failed

    Note over App,Broker: Order saved but event lost!
```

With the outbox pattern:

```mermaid
sequenceDiagram
    participant App as Application
    participant DB as Database
    participant Outbox as Outbox Table
    participant OP as Outbox Processor
    participant Broker as Message Broker

    App->>DB: 1. Save order
    App->>Outbox: 2. Save event (same transaction)
    DB-->>App: Success (both committed)

    Note over OP,Broker: Later, asynchronously...

    OP->>Outbox: 3. Poll for messages
    OP->>Broker: 4. Publish OrderCreated
    Broker-->>OP: Success
    OP->>Outbox: 5. Mark as published

    Note over App,Broker: Both order and event are guaranteed!
```

## How It Works

Three things happen, in order:

**1. Event storage.** When an aggregate is saved through a repository,
any events it raised are written to the outbox table *within the same
transaction* as the aggregate state. If the transaction rolls back,
both disappear together; if it commits, both are durable. An asynchronous
command is written to the outbox too when a stream subscription reads its stream
category. Its row commits with the transaction that submitted the command. Outside a
transaction, the row commits on its own before `domain.process()` returns.

**2. Outbox processing.** The `OutboxProcessor` runs as part of the
Engine, polling the outbox table, publishing each row to the configured
broker, and marking the row as `PUBLISHED` on success. Failures are
retried with exponential backoff. Each poll pushes its status, lock-window,
and retry-window predicates into the database so a healthy outbox issues a
single `SELECT` per tick. When `outbox.max_tick_interval` is set, an idle
processor doubles its poll interval after each empty poll, up to that cap. When
a poll finds a batch, the processor returns to the base `tick_interval`
at once.

**3. Message consumption.** StreamSubscription consumers read from the
broker stream, just as they would for any other message. They have no
awareness of the outbox, it's an implementation detail of the publisher side.

The three steps are reliable because step 1 is transactional with the aggregate
save. Steps 2 and 3 are eventually consistent but never lossy. The processor
publishes each row written in the outbox at least once.

One outbox processor runs per managed database provider that an
aggregate is stored in. A provider configured with `managed = false` gets
none. A domain with one database has one processor; a domain with
aggregates in a `default` database and an `analytics` database has two,
each publishing its own outbox to the configured broker. When no aggregate uses
a provider, the provider gets no processor, because nothing writes to its
outbox. An example is the built-in `memory` provider in a domain that stores
everything in `default`.

See the [Outbox Guide](../../guides/server/outbox.md) for enabling the
outbox, creating the table, configuring retries and cleanup, and
investigating abandoned messages.

### The event store is the durable anchor

Step 1 hides one more ordering detail. A unit of work makes two durable writes
to two independent datastores (the event store and the relational database) and
no transaction spans both. Protean appends events to the
**event store first**, and only then commits the relational transaction that
carries aggregate state and the outbox rows. The event store, the source of
truth for event-sourced replay, is the durable anchor.

A `sql` event store that shares the `default` database is the exception when
the aggregate and its outbox are also on `default`. The store writes the events
inside the relational transaction on `default`, so the events, the aggregate
state and the outbox rows commit or roll back together, and the crash window
below does not exist for that work. The Unit of Work commits `default` before
any other database, so an aggregate or outbox on another database keeps the
window.

This ordering trades an unrecoverable failure for a recoverable one. If the
process dies between the two writes, the events are durable in the store while
their outbox rows never committed. The events exist but would never publish.
For an event-sourced aggregate, **reconciliation** re-derives the missing
outbox rows from the event store. Reconciliation runs automatically on server
startup and on demand via `protean outbox reconcile`. Reconciliation skips a
state-based aggregate's events. A state-based aggregate's relational row is its
state. On a transactional provider that row rolled back together with the
outbox rows, so publishing the event would report a change that was never
saved. On a provider without transactions, such as Elasticsearch, the row can
be saved while its outbox row is lost, and that event stays unpublished. The
full rationale (and why this was chosen over two-phase commit) is in
[ADR-0015](../../adr/0015-event-store-append-as-durable-anchor.md); the
operational walkthrough is in [Recover from a
crash](../../guides/server/outbox.md#recover-from-a-crash-reconciliation).

## External Dispatch for Published Events

Events marked with `published=True` can be delivered to external brokers, other bounded
contexts, partner systems, or analytics pipelines. When `external_brokers` is configured, the
Unit of Work creates additional outbox rows for each external broker, alongside
the internal row:

```mermaid
sequenceDiagram
    participant App as Application
    participant DB as Database
    participant Outbox as Outbox Table
    participant IOP as Internal Processor
    participant EOP as External Processor
    participant IBR as Internal Broker
    participant EBR as External Broker

    App->>DB: 1. Save aggregate
    App->>Outbox: 2a. Internal row (same txn)
    App->>Outbox: 2b. External row (same txn)
    DB-->>App: Success (all committed)

    Note over IOP,EBR: Asynchronously, independently...

    IOP->>Outbox: 3a. Poll (target_broker=default)
    IOP->>IBR: 4a. Publish (full metadata)

    EOP->>Outbox: 3b. Poll (target_broker=partner)
    EOP->>EBR: 4b. Publish (stripped metadata)
```

Each row is processed independently. If the external broker is down, the
internal row publishes normally while the external row retries on its own
schedule.

### External Envelope

External messages use a stripped envelope that removes internal-only fields
(`expected_version`, `asynchronous`, `priority`, event store positions,
`checksum`). The envelope keeps the fields external consumers need: headers for
deduplication, domain context for routing, and user-provided extensions.

For setup, see
[Dispatching Published Events to External Brokers](../../guides/server/external-event-dispatch.md).
For architectural trade-offs, see
[Publishing Events to External Brokers](../../patterns/publishing-events-to-external-brokers.md).

---

## Outbox Message Lifecycle

Messages in the outbox go through several states:

```mermaid
stateDiagram-v2
    [*] --> PENDING: Event raised
    PENDING --> PROCESSING: Worker claims message
    PROCESSING --> PUBLISHED: Broker publish succeeds
    PROCESSING --> FAILED: Broker publish fails
    FAILED --> PENDING: Retry scheduled
    FAILED --> ABANDONED: max_attempts reached
    FAILED --> PENDING: Operator retries
    ABANDONED --> PENDING: Operator retries
    FAILED --> DISCARDED: Operator discards
    ABANDONED --> DISCARDED: Operator discards
    PUBLISHED --> [*]: Cleanup removes
    ABANDONED --> [*]: Cleanup removes (no partition key)
    DISCARDED --> [*]: Cleanup removes
```

Cleanup removes an abandoned row only when it has no partition key. An
abandoned row with a partition key stays in the outbox until someone retries
or discards it with `protean outbox retry` or `protean outbox discard`.

### Message States

| State | Description |
|-------|-------------|
| `PENDING` | Message waiting to be processed |
| `PROCESSING` | Message claimed by a worker |
| `PUBLISHED` | Successfully published to broker |
| `FAILED` | Publishing failed, may be retried |
| `ABANDONED` | Failed `max_attempts` publishes, or has an invalid partition key. Not retried |
| `DISCARDED` | Skipped by an operator, never published, kept for audit |

## Retry Mechanism

Failed messages are retried with exponential backoff. The wait starts at
`base_delay_seconds` and grows by `backoff_multiplier` after each further
failure, up to `max_backoff_seconds`. With a base delay of 10 seconds, a
multiplier of 2, a cap of 60 seconds and five attempts, the schedule is:

```
Publish 1 fails: wait 10 seconds
Publish 2 fails: wait 20 seconds
Publish 3 fails: wait 40 seconds
Publish 4 fails: wait 60 seconds (80 without the cap)
Publish 5 fails: the message is ABANDONED
```

With jitter enabled, each wait is scaled by a random factor whose spread is
`jitter_factor`. Many messages can become due for retry when a broker
recovers, and the random factor spreads their publishes out.

`max_attempts` counts failed publishes, the first one included. After that many
failures, the message is marked `ABANDONED` and
stops retrying. It remains in the outbox table as a durable record of
the failure until cleanup removes it. Cleanup does not remove an
abandoned row with a partition key; see [Message Cleanup](#message-cleanup).

The [`[outbox.retry]` table](../../reference/configuration/index.md#outbox)
gives each default and the exact formula. The
[Outbox Guide](../../guides/server/outbox.md#configure-retries) shows how to
tune them.

## Message Cleanup

`PUBLISHED`, `ABANDONED` and `DISCARDED` rows are purged on a schedule so
the outbox table doesn't grow unbounded. Published rows are kept long
enough to serve as an audit trail; abandoned and discarded rows are kept
long enough to investigate. An abandoned row with a partition key is
never purged: it holds its key's later rows, so it stays until someone
retries or discards it. You can configure the retention windows for published
rows and for abandoned and discarded rows separately. See
[Outbox Guide: Configure cleanup](../../guides/server/outbox.md#configure-cleanup).

## Multi-Worker Support

When running with `--workers N` (see [Multi-Worker Mode](../../reference/server/supervisor.md)), each
worker runs its own `OutboxProcessor`. Messages are claimed atomically at the
database level to prevent duplicate publishing.

### Database-Level Locking

The processor uses an atomic `UPDATE...WHERE` to claim messages. Under READ
COMMITTED isolation (PostgreSQL, MSSQL), concurrent updates on the same row
block until the first transaction commits. Each blocked update then
re-evaluates the WHERE clause, so only one worker succeeds:

```python
--8<-- "concepts/async-processing/outbox/001/domain.py:claim"
```

This prevents the TOCTOU (Time-Of-Check-Time-Of-Use) race condition where two
workers could both read a message as `PENDING` and both attempt to publish it.

### Lock Fields

Each outbox message carries lock metadata:

| Field | Description |
|-------|-------------|
| `locked_by` | Worker identifier that holds the lock |
| `locked_until` | When the lock expires (default 5 minutes) |
| `status` | Current processing state (`PROCESSING` while locked) |

### Lock Lifecycle

1. The worker calls `claim_batch()`, which selects and claims eligible
   messages in one step. A message is eligible under the rules in the `claim`
   example above: it is `PENDING`, `FAILED` and due for retry, or `PROCESSING`
   under an expired lock, and it has retries left. Through `claim()`, each
   claim sets the status to `PROCESSING` and records the worker ID and lock
   expiry.
2. `claim_batch()` returns only the messages this worker won. A message that
   another worker claimed first is not in the batch.
3. The claim commits on its own, before any publishing starts.
4. For each claimed message, the worker publishes to the broker outside any
   transaction. It then records the result in a short `UnitOfWork`: `PUBLISHED`
   on success, or `FAILED` for retry when publishing failed.

### Stale Lock Recovery

If a worker crashes while holding a lock, the lock expires at `locked_until`
(see [Lock Fields](#lock-fields)). The message remains in `PROCESSING` status with
an expired `locked_until` timestamp. Another worker detects the expired lock
and the message becomes eligible for reprocessing.

Each claim adds one to the message's version, and the worker keeps the
version its claim returned. A worker that is still running when its lock
expires can lose the message to another worker's claim. Before it releases
the message, marks it failed or abandons it, the worker checks the stored
version against its own. When they differ, the worker writes nothing, logs
`outbox.message_already_claimed` and leaves the message to the worker that
claimed it last. A stale worker that already published the message marks it
published, because the broker has the message, unless another worker claims
it between the stale worker's read and its save. That save is refused too.

## Operational Signals

The guide lists the outbox counts to monitor and the likely cause when each one
rises. See
[Investigate abandoned messages](../../guides/server/outbox.md#investigate-abandoned-messages).

## Related

- [Using the Outbox](../../guides/server/outbox.md): Enable the outbox, create the table, configure retries and cleanup, investigate abandoned messages.
- [Dispatching Published Events to External Brokers](../../guides/server/external-event-dispatch.md): Routing events to partner systems.
- [Subscription Types](../../reference/server/subscription-types.md): How StreamSubscription consumes outbox-published messages.
- [Server Configuration](../../reference/server/configuration.md): Full configuration reference.
