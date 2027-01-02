# ADR-0015: Event-Store Append as the Durable Anchor in the Commit Sequence

**Status:** Accepted

> Amended November and December 2026 and January 2027, see the amendments to decision 1 and
> [ADR-0048](0048-sql-event-store.md).

**Date:** June 2026

## Context

`UnitOfWork._do_commit` finalizes a transaction by making two separate durable
writes to two different datastores, with no atomicity spanning them:

1. `session.commit()` commits the relational transaction: aggregate state (for
   non-event-sourced aggregates) and every outbox row for the events raised in
   the unit of work.
2. A subsequent loop appends those same events to the event store
   (`current_domain.event_store.store.append(event)`), which for a real
   deployment is a distinct datastore (Message DB today, EventStoreDB at scale).

The order matters. The outbox rows are committed with the relational transaction
in step 1, before the events reach the event store in step 2. If the process
dies or the event-store write fails between the two writes, the relational side
is durable but the event store is missing the events. The consequences differ
by aggregate style:

- For an event-sourced aggregate the event store is the source of truth.
  `from_events()` reconstructs a state that is missing the lost event, so the
  committed write and the replayable history diverge silently. The aggregate's
  optimistic-concurrency version has already advanced and the outbox row exists,
  but the event that justifies them is gone.
- For a CQRS aggregate the relational state is intact, but the event store
  (used for audit and projection rebuilds) is incomplete. The outbox still
  publishes events the store does not contain.

In both cases consumers can receive, through the outbox, events that the event
store has no record of. The divergence is invisible to in-memory tests (a single
store) and to convergence checks; it only appears under a crash in the window
against a real two-store setup.

The constraint that shapes every option is that the relational database and the
event store are independent systems. Neither Message DB nor EventStoreDB
participates in a two-phase commit with the aggregate database. Protean does
not want to take on a distributed-transaction coordinator. So the problem
cannot be solved by making the two writes truly atomic. It must be solved by
choosing which store is the durable anchor, and by turning the corrupting
failure mode into a recoverable one.

Both supported event stores provide the optimistic-concurrency primitive needed
to make a repeated append safe. Message DB appends with an `expected_version`; a
re-append at an already-advanced position is rejected as a conflict.
EventStoreDB goes further: appends are idempotent by `EventId` (re-appending the
same event id at a compatible position is a no-op) and guarded by
`expected_revision`. This is the same concurrency contract recorded in ADR-0013.

## Decision

We will make the event-store append the **durable anchor** of the commit
sequence, and make the relational commit and outbox follow it.

1. **Reorder**: `UnitOfWork._do_commit` appends events to the event store first,
   and only then commits the relational session that carries aggregate state and
   the outbox rows. The event store, which is the source of truth for
   event-sourced aggregates, becomes the first durable write.

   *Amended (November 2026, ADR-0048): a SQL event store that shares the
   `default` database provider appends inside the Unit of Work's transaction.
   Events, aggregate rows, and outbox rows then commit or roll back together,
   so the append is part of the relational commit and is no longer a separate
   durable anchor. As a result, reconciliation has no window to repair. This
   decision applies unchanged to every event store that commits each append on
   its own connection, including a SQL event store configured with
   `database_uri`.*

   *Amended (December 2026, #2107): when an event-sourced aggregate's events
   reach a store that appends on its own connection, the stored append is the
   command's success. A failure after the append, in the before-commit hooks,
   the outbox save or the relational commit, no longer fails the commit.
   Protean logs the failure as `uow.commit_failed`, rolls back the sessions,
   and finishes the commit as a success. Reconciliation rebuilds the lost
   outbox rows of events inside its read limit and the outbox retention
   period. A retry would otherwise apply the command a second time,
   because the events already sit in the stream. Such a Unit of Work also
   refuses any other database write, such as a state-based aggregate, a
   projection or the processed-message marker of an `idempotent=True`
   handler. The commit raises `IncorrectUsageError` before it appends the
   aggregate's events, because a failed relational commit would keep the events and lose those
   writes. A SQL event store that shares `default` keeps the earlier
   behaviour: a failed commit rolls back the append and raises.*

   *Amended (December 2026, #2954): an asynchronous command follows the same
   order when the server reads it from the broker. `domain.process()` appends
   the command to the event store, and the outbox row of the command commits
   with the caller's Unit of Work. A rollback drops the row, so the server
   never runs the command. With no Unit of Work active, the row commits in a
   transaction of its own, and a failure there raises to the caller. The
   relational commit can fail after the append of an event-sourced aggregate's
   events. That commit still counts as a success, so Protean saves the command
   rows again in a new transaction. If that also fails, the rows are lost.
   Protean then logs `uow.queued_commands_lost` with the command ids and does
   not record their idempotency keys, so the caller can submit them again.
   Each database commits on its own, so the row goes to the outbox of a
   database the transaction already writes. It goes to the database of the
   command's aggregate when the transaction writes none, or when the command
   is partitioned by `sequential_by`. Reconciliation does not rebuild command
   rows, because a stored command with no row can come from a rollback.*

   *Amended (January 2027, #3043): `[outbox] enabled` turns the outbox on, and
   it has no default value. Before this amendment, a stream
   `default_subscription_type` turned the outbox on, and a handler that set
   `stream` itself did not. Such a handler initialized without an error and
   never ran under asynchronous processing. The outbox also costs tables, a row
   for each event and a running processor, so the developer states the choice.
   A stated value takes precedence over every other setting. `enable_outbox`
   and the effect of a stream default on the outbox are deprecated, and 0.21.0
   removes both.*

   *`init()` raises `ConfigurationError` when a domain has a stream handler and
   no setting turns the outbox on or off, or when the outbox is off and the handler's messages are
   asynchronous. It also raises when the outbox is on and nothing reads what it
   publishes. `domain.process()` raises before it stores an asynchronous command
   that a stream subscription reads while the outbox is off. A domain can mix
   event-store and stream subscriptions when the outbox is on.*

   *These errors start in 0.19.0 with no release that only warns, which is an
   exception to the transition steps of
   [ADR-0004](0004-release-workflow-and-breaking-change-policy.md). Under
   asynchronous processing, they replace a handler that never ran. Under
   synchronous processing, the handler did run, and the error stops a working
   domain until it states `enabled = false`. In both cases the fix is one line of
   configuration, and the error gives that line.*

2. **Idempotent on retry**: Because a commit can be retried after a partial
   failure (the append succeeds, the relational commit fails), the append must be
   safe to repeat. We rely on the event store's optimistic-concurrency contract,
   keyed on a stable event id (Protean's `_metadata.headers.id`): a repeated
   append of the same events at the same expected position is recognized as
   already-applied and treated as success, while a genuine concurrent write
   surfaces as a real conflict and aborts the commit. EventStoreDB satisfies this
   natively through `EventId` idempotency; Message DB satisfies it through
   `expected_version` plus an already-applied check.

   *Amended (December 2026, #2107): on a store that appends on its own
   connection, a failed relational commit after an event-sourced aggregate's
   append no longer fails the commit, so no retry follows it. A retry after a
   partial failure still follows a failed append, and a failed commit of a
   Unit of Work that appends only state-based aggregates' events.*

3. **Event-store-agnostic**: The decision is expressed as a principle about
   ordering and idempotency, not about a particular backend. It holds unchanged
   for the in-memory store, Message DB, and a future EventStoreDB adapter.

4. **Reconciliation and repair**: Reordering moves the unrecoverable failure (the
   event store missing a committed event) to a recoverable one (events durable in
   the store, but the outbox rows or relational state not yet committed). We will
   provide reconciliation that detects this divergence and repairs it by deriving
   the missing outbox rows from the event store, exposed two ways: an explicit
   **repair command** operators run on demand, and an **automatic sweep on server
   startup** so that a crash before the relational commit self-heals when the
   process restarts (for event-sourced aggregates only, see the amendment
   below). Both ship alongside the reorder, not as a later phase. We
   accept that this is an interim detection-and-repair surface rather than the
   final guarantee (see the outbox-style write-ahead alternative); the intent is
   to maximize detection and recovery while the larger mechanism is deferred.

   *Amended (November 2026, #1908): reconciliation rebuilds outbox rows only for
   events of event-sourced aggregates. For a state-based aggregate the
   relational row is the state, and on a transactional provider that row
   commits or rolls back with its outbox rows. So an event of such an aggregate
   with no outbox row has no saved change behind it. A crash before the
   relational commit therefore self-heals on restart only for event-sourced
   aggregates. On a provider without transactions, such as Elasticsearch, a
   state-based aggregate's saved change whose outbox row was lost stays
   unpublished. The commit order above is unchanged.*

## Consequences

Positive:

- The event store, the source of truth for event-sourced replay, can no longer be
  left missing a committed event. The corrupting failure mode is eliminated.
- The remaining failure window (events stored, outbox or relational state not yet
  committed) is recoverable for event-sourced aggregates: their outbox rows can
  be re-derived from the event store, and the aggregate already reconstructs
  correctly from the store. State-based aggregates' events are not re-derived
  (see the amendment to decision 4).
- The contract is the same across every event store. Adopting EventStoreDB at
  scale needs no change to the commit ordering. EventStoreDB's native `EventId`
  idempotency also makes the retry path simpler than Message DB's.
- The decision composes with the existing optimistic-concurrency and claim
  contract (ADR-0013) rather than introducing a new mechanism.

Negative:

- The relational transaction now stays open across the event-store append round
  trip (the writes are buffered, the event store is appended, then the relational
  session commits). With a nearby Message DB the append is cheap, but with a
  remote or clustered EventStoreDB the round trip lengthens the lock-hold
  window and can increase contention under load. The implementation must keep
  the relational transaction minimal around the append, and we must benchmark
  this against the two-store setup.
- Message DB's retry path needs an explicit already-applied check to distinguish
  a self-retry from a real concurrent-writer conflict. EventStoreDB does not
  need that check, but the framework code must implement both retry paths.
- Reconciliation and repair add two new parts to build, test, and operate: a
  repair command and a startup sweep. The startup sweep adds bounded work to
  server boot (a scan for unreconciled events) and must stay bounded in the
  common case where there is nothing to repair. It does so by reading at most
  the configured window of recent messages and looking up their outbox rows in
  batches. It is the price of not having true cross-store atomicity.
- The reordered commit sequence is not a two-phase commit. A narrow window
  remains in which events are durable but their outbox rows are not yet
  committed. The design makes that window recoverable for event-sourced
  aggregates, but it does not remove the window.

## Alternatives Considered

**Outbox-style write-ahead for the event store.** Write the pending event-store
appends into the relational transaction itself (atomic with aggregate state and
the outbox), then have a background processor append them to the event store
idempotently, exactly as the outbox publishes to brokers. This makes the
relational commit the single atomic boundary and is the most robust end state.
We deferred it because it is a substantially larger build (a new pending-writes
store, a processor, ordering and version guarantees) and makes the event store
eventually consistent. Read-your-own-writes then breaks for event-sourced
aggregates unless the read path also consults the pending writes. We record the
write-ahead approach as the likely future direction beyond this decision.

**Same-transaction append when the stores coincide.** When the event store is
backed by the same relational database as the aggregate, the append can join the
same transaction and be truly atomic. This is a real win for that configuration
but does not help the deployments that matter here, where the event store
(Message DB, EventStoreDB) is a separate system.

**Two-phase commit across the stores.** Rejected. Neither Message DB nor
EventStoreDB offers practical XA participation with the aggregate database. A
distributed-transaction coordinator adds complexity and operational fragility
that the framework does not want to own.

**EventStoreDB subscriptions as the delivery mechanism.** At scale,
EventStoreDB's persistent subscriptions and `$all` stream can drive broker
delivery directly, which would let the event store replace the relational outbox
for the publish path. That change solves almost all of the two-store problem:
the event store becomes both the source of truth and the reliable-delivery
mechanism, and there is no separate outbox transaction left to keep consistent.
This is the natural evolution once an EventStoreDB adapter exists. The decision
here is the correct interim step toward EventStoreDB subscriptions for
delivery, and Protean will not have to undo it to adopt them.

**Document the window only.** The issue that raised this problem asked, at
minimum, to document the window and provide a repair path. Documentation alone
leaves the corrupting failure mode in place for event-sourced aggregates. That
failure mode is the core defect, so documentation is insufficient on its own.
We keep the repair path as part of this decision, but the reorder in decision 1
is the change that stops the event store from missing committed events.

## References

- In 0.19 the event store's `append` moved to the `EventStore` service, so the
  call in Context is now `current_domain.event_store.append(event)`. See the
  [0.19 migration guide](../guides/migration/v0-19.md#eventstore-moved-to-proteaninfra).
