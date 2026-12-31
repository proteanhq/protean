---
section: true
order: 50
checklist: migrate-data
---
## Event-sourced commits on an own-connection event store

The memory and Message DB event stores commit each append on their own
connection. A SQL event store with its own `database_uri` does the same. On
such a store, the Unit of Work appends an event-sourced aggregate's events
before it commits the database sessions.

Before, a failure after the append raised `TransactionError`, and the events
stayed in the stream. A retry of the command then applied it a second time.

Two things change for a Unit of Work that appends an event-sourced
aggregate's events to such a store:

1. A failure in a before-commit hook, the outbox save or the database commit
   no longer fails the commit. Protean logs it as `uow.commit_failed`, rolls
   back the sessions, and finishes the commit. `protean outbox reconcile`
   rebuilds the lost outbox rows. The outbox sweep at server startup rebuilds
   them for the `default` provider only. For another provider, run
   `protean outbox reconcile --provider=<name>`.
2. The commit raises `IncorrectUsageError` before it appends the aggregate's
   events when any other database write ran in the same Unit of Work. Such writes include a
   state-based aggregate, a projection and the processed-message marker of an
   `idempotent=True` handler:

```text
IncorrectUsageError: Event-sourced aggregate `Order` cannot commit in the same
Unit of Work as other database writes: aggregate `Inventory`. The event store
commits its append on its own connection, so a failed database commit would
keep the events and lose these writes. Commit each change in its own Unit of
Work, and connect them with domain events.
```

A SQL event store that shares the `default` provider appends inside the Unit
of Work's transaction. It keeps the earlier behaviour on both points.

### Who is affected

Code that saves an event-sourced aggregate with new events beside a
state-based aggregate, a projection or another database write in one Unit of
Work, on a memory, Message DB or separate SQL event store. Two event-sourced
aggregates still commit together. Move the other write to a handler of the
event-sourced aggregate's event.

A subscriber or projector with `idempotent=True` that processes a command
synchronously is also affected. Its processed-message marker is a database
write. Drop `idempotent=True`, and pass the subscriber's name and the broker
message's id as the command's `idempotency_key`. The
[subscribers guide](../consume-state/subscribers.md#idempotent-optional-default-false)
shows the change.

`protean check` reports two of these cases as
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](../../reference/fitness-functions.md#es-append-mixed-with-database-write),
an error that fails the check. The first is a handler method where one run adds
an event-sourced aggregate and a state-based aggregate or a projection. The
second is an idempotent subscriber that processes a command of an event-sourced
aggregate synchronously. The check does not report an idempotent projector.
