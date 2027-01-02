# Consistency and delivery guarantees

Applies to: DDD · CQRS · Event Sourcing

This page states what Protean promises for each port and adapter: the order in which writes and messages arrive, how many times they take effect, when a write becomes visible, and the isolation each promise needs. Conformance and property tests cite a row here as their expected behavior.

A guarantee is only what this page lists. Some adapters are stronger than their port requires (for example, one backend returns rows in a stable order without an explicit `order_by`). The page marks each such case as extra behavior that can change in any release.

## Summary

| Part                                            | Ordering                                             | Delivery and atomicity                                 | Consistency                             | Concurrency                             |
| ----------------------------------------------- | ---------------------------------------------------- | ------------------------------------------------------ | --------------------------------------- | --------------------------------------- |
| [Aggregate persistence](#aggregate-persistence) | None without `order_by`                              | One transaction per Unit of Work (relational adapters) | Read-your-writes inside a Unit of Work  | OCC on the aggregate root               |
| [Event store](#event-store)                     | Per stream; categories and `$all` by global position | One append per message                                 | Read-your-writes                        | OCC on the expected version             |
| [Subscriptions](#subscriptions-delivery)        | Per category; `$all` holds at gaps                   | Sync: at-most-once. Async: at-least-once               | Sync: read-your-writes. Async: eventual | One worker per event-store subscription |
| [Outbox](#outbox)                               | By priority, then write order                        | At-least-once to the broker                            | Eventual                                | No row claimed twice                    |
| [Broker](#broker)                               | FIFO promised only on Redis Streams                  | At-least-once, except Redis PubSub (at-most-once)      | Eventual                                | Depends on the adapter                  |
| [Cache](#cache)                                 | None                                                 | Best-effort, not durable                               | No transactions                         | No atomic multi-key operations          |

Terms used on this page

| Term                | Meaning                                                                                                                                                                                                                                                                                               |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Per-stream order    | Order within one aggregate stream or queue.                                                                                                                                                                                                                                                           |
| Global order        | Order across streams.                                                                                                                                                                                                                                                                                 |
| At-least-once       | A message is delivered one or more times. A consumer can see duplicates after a crash or retry and has to tolerate them.                                                                                                                                                                              |
| At-most-once        | A message is delivered zero or one time. A message lost on failure is not redelivered.                                                                                                                                                                                                                |
| Exactly-once effect | Duplicates can still arrive, but an idempotency check applies the effect once. Protean never promises exactly-once delivery, and offers exactly-once effect only where you opt in.                                                                                                                    |
| Read-your-writes    | A reader that made a write sees it on a later read.                                                                                                                                                                                                                                                   |
| Eventual            | A write becomes visible to readers after some delay.                                                                                                                                                                                                                                                  |
| OCC                 | Optimistic concurrency control. An aggregate carries a `_version`, an update asserts the expected version in the same step as the write, and a stale write raises `ExpectedVersionError`. See [ADR-0013](https://docs.proteanhq.com/dev/adr/0013-optimistic-concurrency-and-claim-contract/index.md). |
| Outbox              | The table a Unit of Work writes outgoing messages into, in the same transaction as the domain write, for dispatch after the commit.                                                                                                                                                                   |
| Recovery stream     | Where a subscription records a failed message's position for a later retry.                                                                                                                                                                                                                           |
| Idempotency store   | The Redis-backed store that deduplicates commands by `idempotency_key`.                                                                                                                                                                                                                               |

______________________________________________________________________

## Aggregate persistence

A repository saves an aggregate through a Unit of Work. The aggregate root is the concurrency boundary ([ADR-0013](https://docs.proteanhq.com/dev/adr/0013-optimistic-concurrency-and-claim-contract/index.md)), so OCC checks the root's `_version` on both write paths: `repository.add` and the DAO's `update()`, which both persist through `save()`.

| Adapter                               | Ordering without `order_by`   | Atomicity                                | OCC check                                         | Isolation                      |
| ------------------------------------- | ----------------------------- | ---------------------------------------- | ------------------------------------------------- | ------------------------------ |
| **Memory**                            | Insertion order, not promised | Copy-on-write session, visible at commit | Compare-and-set at commit                         | One process, per-provider lock |
| **PostgreSQL, MSSQL, MySQL, MariaDB** | None                          | One transaction per Unit of Work         | Conditional `UPDATE … WHERE _version = :expected` | READ COMMITTED                 |
| **SQLite**                            | None                          | Autoflushed session                      | Conditional `UPDATE`, as above                    | Writers serialized             |
| **Elasticsearch**                     | None                          | None: each write takes effect at once    | `if_seq_no` / `if_primary_term`                   | None                           |

### Read-your-writes

Within a Unit of Work, every repository on one provider shares a session, and a read sees the Unit of Work's own uncommitted writes. On the relational adapters this covers `filter`, `count`, `exists` and `get`, and uniqueness validation inside the Unit of Work. A rollback discards the Unit of Work's uncommitted writes. Across Units of Work, the relational adapters show only committed state.

Within a Unit of Work, `get()` or a query for an aggregate already loaded or saved returns the same instance, with its unsaved changes. A QuerySet runs its query again when code reads it in a different transaction.

### No lost update

Two concurrent updates to one aggregate cannot both succeed. On the relational adapters the version check and the write are one conditional `UPDATE`, which is atomic at READ COMMITTED. Protean opens every engine at READ COMMITTED ([ADR-0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md)), including MySQL and MariaDB, whose own default is REPEATABLE READ. Running below READ COMMITTED is unsupported. SQLite has no READ COMMITTED level: it serializes writers, and a contended write raises `SQLITE_BUSY`. On Memory, commit re-checks each aggregate's version against the live store under the provider lock, so aggregate-level concurrency tests can run against it.

Each committed transaction that saves a state-based aggregate raises its `_version` by one, however many times the code adds the aggregate. Saving an aggregate that has no change and no new event leaves `_version` as it is. The same instance can be saved again without a reload. A rollback puts the version and the changed flags of the instance back. On a provider that keeps its writes, such as Elasticsearch, a rollback leaves them.

### No save inside an open change

While a change to an aggregate is open, a save of the aggregate or of one of its child entities raises `IncorrectUsageError` and writes no row or event. The rule covers `repository.add()` and the DAO methods `save()`, `save_if_absent()` and `update()`. `UnitOfWork.commit()` raises the same error for an aggregate it saved, and the Unit of Work stays in progress.

A change is open in these places:

- Inside an `atomic_change` block. Protean runs aggregate enrichers inside one. It also refreshes the `timestamp(on="save")` fields of the aggregate, and of its child entities, inside one. When an aggregate raises an event, `raise_()` runs the `@apply` method inside one too. A replay, such as the load of an event-sourced aggregate, opens no block.
- Inside an `@invariant.pre` method that a field assignment, or a list call on a child list field, runs.
- Inside an `@invariant.post` method that a list call on a child list field, or an assignment to a child list field or a single child field, runs.
- Inside an `@invariant.post` method that runs when an `atomic_change` block ends. On an event-sourced aggregate, `raise_()` runs these methods after the `@apply` method. For the first event, `raise_()` also runs them on a copy of the aggregate, and this rule does not cover a save of that copy. Such a save can store an event that the invariant raised on the copy, even when the invariant then refuses the change.

### No double claim

For queue-style claiming, such as the outbox, every backend claims each row once, as the `claim` contract (ADR-0013) requires. PostgreSQL uses its own `claim`, which runs `SELECT … FOR UPDATE SKIP LOCKED`. Every other backend uses Protean's portable claim, a guarded read-then-update, which gives the same guarantee but blocks where PostgreSQL skips.

### Known exceptions

- **Child entities**: Children are not versioned on their own. Editing, adding or removing a child advances the root's `_version`, so two concurrent saves that change different children of one aggregate conflict.
- **Elasticsearch**: Has no transactions. Each write takes effect at once and is not rolled back, so other readers still see the writes of a rolled-back Unit of Work. A lost claim race surfaces as a version conflict, so Elasticsearch is not recommended as a claim store.
- **Memory**: A single-process test and development store, with no cross-process coordination.
- **Nested Units of Work**: A Unit of Work started inside another of the same domain joins the outer transaction. There are no savepoints, so a nested rollback rolls back the whole transaction. This holds on every adapter. When a nested Unit of Work fails and the code catches the error, the outermost commit rolls back and raises the same exception object.
- **Ordering**: Without sort keys, SQLAlchemy appends `ORDER BY <pk> ASC` and Memory keeps insertion order. Neither is part of the contract. Pass `order_by`. A projection query with no `order_by()` call sorts by the `order_by` option of the projection.

How this holds

On PostgreSQL, MSSQL, MySQL and MariaDB each Unit of Work is one database transaction ([ADR-0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md)), with `autoflush=True`. A childless aggregate, a parent with its children, and several aggregates all commit or roll back as a unit, and a rollback leaves no orphaned parent. The outbox row is saved on the same session and committed by the same `session.commit()` as the domain write. For an event-sourced aggregate the event-store append is written before the relational commit, outside this transaction (ADR-0015). A `sql` event store that shares the `default` database is the exception: it writes the append on this session just before the commit, inside this transaction. `tests/conformance/database/test_read_your_writes.py` pins read-your-writes and the commit or rollback of aggregates as a unit on every database that declares `TRANSACTIONS`. `tests/adapters/database/sqlalchemy_repo/postgresql/test_postgresql_uow_atomicity_and_ryw.py` and its MSSQL mirror pin the checks that need a second connection while the Unit of Work is open.

On Memory each session works on a deep copy. At commit, under the per-provider lock, `MemorySession.commit` compares each aggregate's `_version` with the live store and merges only the records the session changed. It also compares each row that `update_all` wrote with the row the session held before its first write to it. The second of two overlapping sessions raises `ExpectedVersionError`, and sessions that write different records do not overwrite each other.

______________________________________________________________________

## Event store

The event store is the source of truth for event-sourced aggregates. Reads follow the read-position contract ([ADR-0024](https://docs.proteanhq.com/dev/adr/0024-event-store-read-position-contract/index.md)): a stream pages by its per-stream `position`, and a category or `$all` read pages by `global_position`, inclusive and ascending.

| Adapter       | Per-stream order   | Global order                                                                                                                                                                                                                            | Append and OCC                                                                                                                                                                                                                                                                                                              | Consistency                                                                                                                                                                            |
| ------------- | ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Memory**    | Gapless `position` | `global_position`, no gaps                                                                                                                                                                                                              | Atomic under a per-store lock, safe for concurrent writers in one process                                                                                                                                                                                                                                                   | Read-your-writes, in process                                                                                                                                                           |
| **MessageDB** | Gapless `position` | `global_position`, gap-free within a category                                                                                                                                                                                           | `write_message` stored procedure with `expected_version`                                                                                                                                                                                                                                                                    | Read-your-writes once `append` returns                                                                                                                                                 |
| **sql**       | Gapless `position` | `global_position`, ordered within a category. A shared PostgreSQL store can commit a lower position after a higher one across categories ([limitations](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#limitations)) | One transaction checks the expected version and inserts under a lock (per category on PostgreSQL, the whole file on SQLite), and a unique `(stream_name, position)` constraint backs the check ([how writes stay consistent](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#how-writes-stay-consistent)) | Read-your-writes once the write commits. A store that shares `default` holds its events until the Unit of Work commits. A store with its own `database_uri` commits each write at once |

[ADR-0048](https://docs.proteanhq.com/dev/adr/0048-sql-event-store/index.md) is the `sql` store's design record.

### Known exceptions

- **Append is per message**: A Unit of Work that raises several events makes one OCC-checked append per event. They are not one atomic batch. A `sql` store that shares the `default` database is the exception: it checks and inserts the events at commit, in the Unit of Work's transaction, so they commit or roll back together.
- **MessageDB global gaps**: A rolled-back append uses up its `global_position`, so positions across categories can have gaps. Within one category there are none, because MessageDB holds a per-category advisory lock until commit.
- **Memory append survives a rollback**: The memory store writes each append at once, outside the Unit of Work, as MessageDB does. A Unit of Work that rolls back leaves its appended events in the store.
- **Failure after the append**: The memory store, MessageDB and a `sql` store with its own `database_uri` commit each append on their own connection. When a before-commit hook, the outbox save or the database commit then fails for an event-sourced aggregate's events, the commit does not raise. Protean logs `uow.commit_failed`, rolls back the database sessions and finishes the commit. The [outbox sweep](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#automatic-startup-sweep) rebuilds the lost outbox rows.
- **No other database write beside the events**: On such a store, a commit of an event-sourced aggregate's events raises `IncorrectUsageError` when another database write ran in the same Unit of Work. Protean raises it before it appends the events.

Interim: not yet a stable contract

The event-store append is written first, and the relational and outbox commit follows it without a shared transaction. A `sql` event store that shares the `default` database is the exception: it writes the append in the Unit of Work's transaction on `default`, so the append and the relational and outbox rows on that database commit together. For event-sourced aggregates, a reconciliation sweep at startup closes the window between the append and the commit. The sweep checks each recent event of an event-sourced aggregate. When the event has lost its internal outbox row, the sweep rebuilds its rows, including the external-broker rows of a `published` event. It skips events older than the cleanup retention. A state-based aggregate's event with no outbox row is not rebuilt. On a transactional provider its aggregate row commits or rolls back together with its outbox rows. On a provider without transactions, such as Elasticsearch, the row can be saved while its outbox row is lost, and that event stays unpublished. [ADR-0015](https://docs.proteanhq.com/dev/adr/0015-event-store-append-as-durable-anchor/index.md) records the commit order. This behavior can change.

______________________________________________________________________

## Subscriptions & delivery

A domain event or command is handled either synchronously, inline at commit, or asynchronously, by a background subscription that reads it from the event store.

|                    | Synchronous                                                                                                                          | Asynchronous                                                      |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------- |
| **When it runs**   | Inline, after the commit                                                                                                             | Background engine, after the event is durable                     |
| **Delivery**       | At-most-once                                                                                                                         | At-least-once                                                     |
| **Ordering**       | Breadth-first chain order ([ADR-0053](https://docs.proteanhq.com/dev/adr/0053-run-each-sync-event-handler-under-its-event/index.md)) | Per category by `global_position`; `$all` by `global_position`    |
| **Consistency**    | Read models updated before `domain.process()` returns                                                                                | Eventual                                                          |
| **Retry**          | In place, on a version conflict or a configured transient error                                                                      | Up to `max_retries` on a recovery pass                            |
| **Terminal state** | The error reaches the caller                                                                                                         | `Exhausted`: position dropped, listed by `protean eventstore dlq` |

See [EventStoreSubscription Options](https://docs.proteanhq.com/dev/reference/server/configuration/#eventstoresubscription-options) for the default of each setting named below.

### Synchronous handlers

A synchronous handler runs after the aggregate write has committed. Its failure does not roll back that write. The caller gets a [`TransactionError`](https://docs.proteanhq.com/dev/reference/exceptions/#transactionerror) for a failure of any type, `ExpectedVersionError` included. Its `__cause__` is the handler's exception.

The other handler classes of the event still run. When several handlers fail, the `__cause__` is an `ExceptionGroup` that holds their exceptions.

A command handler does not rerun when a synchronous handler fails, because neither [retry policy](https://docs.proteanhq.com/dev/reference/configuration/#version-retry) matches a `TransactionError` by default. Protean reruns a method of an event handler or a projector in place when that method's own save raises `ExpectedVersionError`. It also reruns the method on a [transient error](https://docs.proteanhq.com/dev/reference/configuration/#transient-retry) when that retry is enabled. The caller sees the error only after the last rerun fails. A process manager's method does not rerun.

### Asynchronous delivery

The read cursor advances after each message, including a failed one, whose failure is first recorded to the recovery stream. The cursor is saved every `position_update_interval` messages, so a crash re-delivers up to that many. Handlers have to tolerate duplicates. Read models update through the event-store subscription. With a stream subscription, they update from the internal broker that the outbox publishes to.

### Failure handling

A failed message is retried up to `max_retries` times, every `recovery_interval_seconds`. After the last retry the subscription marks the position `Exhausted`, drops it from tracking, and emits a `handler.failed` event. The `Exhausted` record is written to the subscription's `failed-*` stream, and the position stays exhausted until a replay or purge writes a later record for it. [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) lists, inspects, replays and purges these positions. The subscription status counts them as `dlq_depth`. Broker and stream subscriptions use dead-letter queue streams instead; see [Dead-letter queues](#dead-letter-queues).

### Recovery of a failed message is crash-safe

With recovery on (the default), a crash never drops a failed message: the failure is recorded to the recovery stream before the cursor moves past it. With `enable_recovery=False`, a failed message is dropped on purpose, with no tracking and no retry.

How this holds

The failure record is written per message, and the cursor is saved in batches, so the record is always durable before the saved cursor passes the message. Two failure cases follow:

- **The record write fails**: It raises before the cursor advances, and the next poll reads and retries the message.
- **The process crashes after the record is written**: If the saved cursor is behind the message, the message is read again. If the saved cursor is past it, the recovery pass finds the record.

`specs/Recovery.tla` model-checks this protocol. See [How the guarantees are checked](#how-the-guarantees-are-checked).

### Exactly-once effect

You can opt in at three places:

- **Projectors**: `class X(Projector, idempotent=True)` on a relational provider records `(message_id, handler)` in the same transaction as the read-model write, so a redelivered message does not run the handler method again ([ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md)). On the in-memory provider the check covers every recorded message, but no unique index backs it, so it gives no protection against concurrent delivery. Markers older than the [retention window](https://docs.proteanhq.com/dev/reference/configuration/#consume_idempotency) are pruned when an operator runs [`protean idempotency cleanup`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md), and a redelivery after that is applied again. A marker holds the name of the handler method, so a redelivery after you rename the method is applied again too.
- **Subscribers**: `class X(Subscriber, idempotent=True)` records `(message_id, handler)` in the database named by its `database` option, in the same unit of work as the subscriber's writes. The message id is the payload's `metadata.headers.id`, and a payload without it, or with one over 255 characters, fails. On a relational provider a unique index also stops concurrent duplicates. On the in-memory provider it covers redelivery one after another only. A command the subscriber issues through `domain.process` is not rolled back on an event store that writes outside the unit of work, such as Message DB, so a redelivery after a raise issues it again. The same `protean idempotency cleanup` run prunes its markers ([ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md)).
- **Commands**: A command with an `idempotency_key` is deduplicated against the idempotency store, and only when that store is active. Accepted and successful entries expire after `ttl`, and failed ones after `error_ttl`. See [`idempotency`](https://docs.proteanhq.com/dev/reference/configuration/#idempotency) for both keys. For a command handled synchronously, Protean records the key after the outer transaction commits. For an asynchronous command that the engine handles, it records the key once the command is stored for the engine. Inside an active Unit of Work, that is after the commit in two cases: the engine reads the command from the broker, or the event store writes the command with that commit. When JSON cannot encode the handler's result, Protean logs the failure and does not record the key, so a repeat of the command runs it again.

An idempotent projector or subscriber stores each broker message it publishes on its marker, in the same transaction, and sends the message after the commit. A second write then clears the stored messages. A redelivery that finds stored messages sends them and skips the handler. The marker holds each message as JSON text, so a message sent again carries a string in place of a `datetime` or a `UUID`. Each stored message is sent at least once while Protean still redelivers the message that triggered it. A message is sent again when the process stops between the send and the clear, when the clear fails, or when a later send of the same commit fails. The stored messages stay unsent once the redeliveries end or the marker is gone:

- **Retries run out**: After `max_retries` attempts, a broker subscription or an unpartitioned stream subscription moves the message to the dead-letter queue, or discards it when the dead-letter queue is off. A partitioned stream subscription halts the partition and leaves the message pending for an operator. An event-store subscription with recovery on records the message as exhausted and stops retrying it.
- **Recovery is off**: An event-store subscription with `enable_recovery=False` moves past the failed message.
- **Cleanup runs**: `protean idempotency cleanup` deletes a marker older than the retention window, with the messages it holds.
- **A projection is rebuilt**: A [rebuild](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) deletes the projector's markers with the messages they hold.

### Subscription ordering

A category subscription delivers in ascending, contiguous `global_position` order, which keeps each stream in order. A `$all` subscription delivers in ascending `global_position` order. That is the order positions were assigned. Commit order and causal order across categories are not preserved.

### No silent skip for `$all`

No committed `$all` event is skipped without a log entry. Across categories a lower `global_position` can commit after a higher one. A `$all` subscription therefore processes only the contiguous run from its cursor and holds at the first gap ([ADR-0025](https://docs.proteanhq.com/dev/adr/0025-all-subscription-gap-safety/index.md)). When a gap stays open for `gap_timeout_seconds`, the subscription treats it as a rollback, logs it, and continues past the gap. A commit slower than that timeout is therefore logged and dropped. A snapshot row also takes a `global_position`. The subscription counts that position as present, so it never holds at a snapshot. Single-category subscriptions have no gaps and skip this check.

### Single writer

Event-store subscriptions have no cluster-wide owner, so Protean refuses to start a second worker while one is registered. The operator can override this with `acknowledge_event_store_risk`. If the domain cannot be classified at startup, the check lets the workers start. To scale an event handler, projector or process manager across workers, use a stream subscription with Redis consumer groups, and turn the [outbox](#outbox) on. The same applies to a command handler that runs asynchronous commands.

______________________________________________________________________

## Outbox

When a Unit of Work commits, it writes one outbox row for the internal broker for every event, in the same transaction. An event marked `published=True` gets one more row for each external broker. An outbox processor then claims them and publishes them to the broker, so the domain commit does not depend on the broker being up.

| Dimension          | Guarantee                                                                                                                                                                                                                                                     |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Delivery**       | At-least-once to the broker                                                                                                                                                                                                                                   |
| **Ordering**       | By priority, then write order within a priority                                                                                                                                                                                                               |
| **Deduplication**  | One row per `(message_id, target_broker)`                                                                                                                                                                                                                     |
| **Terminal state** | `abandoned` after [`[outbox.retry].max_attempts`](https://docs.proteanhq.com/dev/reference/configuration/#outbox) failed publishes, with exponential backoff. On a broker that partitions streams, a row with an invalid partition key is `abandoned` at once |
| **Crash recovery** | A startup sweep rebuilds missing internal rows of event-sourced aggregates' events from the event store                                                                                                                                                       |

### Outbox ordering

Rows are claimed by priority first, so a later message with a higher priority can overtake an earlier one. Within a priority, rows are claimed by `created_at` (when the Unit of Work built the row, just before the commit) and then by `sequence_number`, the event's position in its commit. One aggregate's events are therefore published in commit order. `id` breaks a tie between rows that match on the other three.

The Unit of Work sets `sequence_number`:

- The first event of a commit gets 0, and each later event gets the next number. Each database provider has its own count.
- The Unit of Work numbers the events of one aggregate, in the order raised, before the events of the next.
- All rows written for one event, the internal row and one row per external broker, have the same number.
- The startup sweep numbers the rows it rebuilds in event store order.

Rows of different aggregates are claimed in the order the rows were built. That order can differ from the order their commits finished.

The outbox can still publish one aggregate's events out of commit order in these cases:

- **A retried row or a second worker**: A category partitioned with `sequential_by` is the exception.
- **Host clocks**: The clock of the host that wrote the row sets `created_at`. When two hosts' clocks disagree, or a clock steps back, a later commit can get an earlier `created_at`.
- **`DATETIME` rounding**: A SQL Server outbox table created before 0.19 and [not converted](https://docs.proteanhq.com/dev/guides/migration/v0-19/#sql-server-stores-datetime-as-datetime2) rounds `created_at` to about 3 ms. Two commits in the same step share a `created_at`, and each numbers its events from 0, so their rows can interleave.

End-to-end FIFO through the outbox is therefore not promised.

A category partitioned with [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-outbox-keeps-a-key-in-order) keeps a key's rows in write order for each target broker and priority lane. That is commit order for one aggregate instance, but not always across several instances that share a key. A later row is claimed only when every earlier row of its key is published, discarded, or claimed in the same call. An earlier row that is in flight or failed holds the key. An abandoned row halts the key until an operator retries or discards the row (`protean outbox retry` or `protean outbox discard`).

### Known exceptions

- **Redelivery**: After a crash between `broker.publish` and marking the row published, the outbox processor delivers the message again.
- **Abandoned rows**: An `abandoned` row (`OutboxStatus.ABANDONED`) is not delivered. It is kept for inspection and cleaned up after a retention period. A row with a partition key is the exception: it stays, because it halts its key. An operator can send an abandoned row again with `protean outbox retry`, or skip it with `protean outbox discard`.
- **Discarded rows**: A discarded row (`OutboxStatus.DISCARDED`) is never delivered. It is cleaned up after the abandoned retention period.
- **Crash recovery limits**: The sweep rebuilds one row per configured external broker for a `published` event, but only when the event's internal row is also missing. External rows lost on their own are not rebuilt, and events older than the outbox cleanup retention are skipped (ADR-0015). State-based aggregates' events are never rebuilt. On a provider that keeps writes without a transaction, such as Elasticsearch, a state-based aggregate's row can be saved while its outbox row is lost, and that event stays unpublished.

______________________________________________________________________

## Broker

Brokers carry messages to external subscribers. Inside a Unit of Work, `publish` waits until after the database commit. Each broker declares the capability flags it supports. Inline declares `PUBLISH`, `SUBSCRIBE`, `CONSUMER_GROUPS`, `ACK_NACK`, `DELIVERY_GUARANTEES` and `DEAD_LETTER_QUEUE`. Redis PubSub declares `PUBLISH`, `SUBSCRIBE` and `CONSUMER_GROUPS`. Redis Streams declares the flags of Inline plus `MESSAGE_ORDERING`, `BLOCKING_READ`, `STREAM_PARTITIONING` and `STREAM_RETENTION`. A broker without a capability returns empty or warns.

| Adapter           | Ordering                                       | Delivery                                                        | Durability                        |
| ----------------- | ---------------------------------------------- | --------------------------------------------------------------- | --------------------------------- |
| **Inline**        | Per-stream FIFO in practice, not promised      | At-least-once, with ack, nack and backoff                       | In process only                   |
| **Redis PubSub**  | Per-stream FIFO in practice, not promised      | At-most-once                                                    | Lost messages cannot be recovered |
| **Redis Streams** | Per-stream FIFO, promised (`MESSAGE_ORDERING`) | At-least-once, through the `XREADGROUP` pending list and `XACK` | Durable in Redis                  |

### Broker ordering

Ordering is part of the contract only where the adapter advertises `MESSAGE_ORDERING`, which today is Redis Streams. Code meant to run on any broker cannot depend on Inline or PubSub order. For `published` domain events the outbox sets the end-to-end order (see [Outbox ordering](#outbox-ordering)), and the broker keeps the order the outbox published in.

### Known exceptions

- **Redis PubSub batch loss**: The consumer position advances across a whole batch before any message in it is processed, so a crash loses every unprocessed message in the batch (up to `messages_per_tick`). Concurrent consumers in one group can also duplicate one message and skip another.
- **Inline durability**: Messages live in the process and are lost when it exits.

### Dead-letter queues

The subscription owns retry and dead-lettering for the stream it consumes ([ADR-0042](https://docs.proteanhq.com/dev/adr/0042-subscription-owns-retry-and-dead-lettering/index.md)). For a subscription-consumed stream the dead-letter destination is the `{stream}:dlq` stream the subscription publishes. The Inline broker redelivers a nacked message with no retry limit of its own.

The adapters differ when a stream is consumed straight off the broker, with no subscription. The Inline broker moves a message to its own dead-letter queue on exhausted retries and on in-flight timeout. Redis Streams can inspect and replay `:dlq` streams, but it does not fill them itself. It leaves a nacked message pending.

A failed publish to the dead-letter queue does not lose the message. On both Redis Streams and Inline the source is acknowledged only after the dead-letter publish succeeds. Until then the message is nacked after `retry_delay_seconds` and keeps its retry count. The move to the dead-letter queue is retried at the same interval as other retries. With `enable_dlq=False`, an exhausted message is acknowledged and discarded.

______________________________________________________________________

## Cache

The cache holds projections keyed by id, with pattern queries. It is best-effort and not durable, with a per-key TTL (300 seconds by default). It promises no ordering, no transactions and no atomic multi-key operations. The Memory cache lives in the process and is lost on exit. The Redis cache is as durable as the Redis deployment is configured to be.

______________________________________________________________________

## How the guarantees are checked

Conformance and property tests cite a row on this page as their expected behavior.

Four protocols have model-checked TLA+ specifications under [`specs/`](https://github.com/proteanhq/protean/tree/main/specs): the `$all` checkpoint advance, the outbox publish, the aggregate OCC commit, and failure recovery. Up to a bound, the TLC model checker explores every interleaving of out-of-order commits, lock expiry, redelivery, crashes, concurrent writers, and handler failures. It checks the invariants that state these guarantees in every state it reaches. `specs/README.md` maps each invariant to its guarantee here. Each spec has a revert test that puts the original bug back and confirms the model catches it.

The specs check the design. They are re-run when a protocol changes, and are not part of CI.

______________________________________________________________________

## Out of scope

- **Delivery of `published` events across bounded contexts**: Whether a `published=True` event carries a delivery guarantee to external subscribers is not settled yet. [ADR-0002](https://docs.proteanhq.com/dev/adr/0002-event-publication-visibility/index.md) records the `published` option and the broker routing, and does not decide this guarantee.
- **Nested Units of Work**: An inner Unit of Work has no commit of its own; see [Known exceptions](#persistence-exceptions) under Aggregate persistence.

______________________________________________________________________

## Related reading

- [Applicability charter](https://docs.proteanhq.com/dev/overview/applicability/index.md): Whether Protean fits your system at all, before you weigh this contract.
- [Versioning policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md): A weakened guarantee here is a breaking change; this is how such changes are handled.
- [Stable surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md): What the compatibility contract covers, tier by tier.
