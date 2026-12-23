# Unit of Work

DDD CQRS ES

Every meaningful state change in a Protean application (persisting an aggregate, raising domain events, and writing to the outbox when the outbox is on) must happen atomically. On one transactional database provider, either all of it commits or none of it does. [Multi-provider sessions](#multi-provider-sessions) and [A stored append is the command's success](#a-stored-append-is-the-commands-success) describe the exceptions. The Unit of Work (UoW) is the mechanism that makes this guarantee.

In most application code you never interact with the UoW directly. Two decorators automatically wrap each invocation in a UoW: `@handle` on command/event handler methods and `@use_case` on application service methods. You still need to know how the UoW works, because it decides when your changes are committed, what happens on failure, and how events reach the outside world.

## Who creates the UoW?

You almost never need to create a UoW yourself. Protean's decorators create the UoW for you:

| Decorator                                  | Creates UoW? | Details                                                                                                                                                                                                   |
| ------------------------------------------ | ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@handle` on command handler methods       | Yes          | Each handler method runs inside its own UoW.                                                                                                                                                              |
| `@handle` on event handler methods         | Yes          | Each handler method runs inside its own UoW.                                                                                                                                                              |
| `@use_case` on application service methods | Yes          | Runs inside a UoW. If one is already active (for example the service is called from a command handler), it joins that one instead of opening its own (see [Nested Units of Work](#nested-units-of-work)). |
| `repository.add()` outside a handler       | Yes          | If no UoW is in progress, `add()` creates a temporary one, commits it immediately after persisting, then discards it.                                                                                     |

Each top-level handler invocation runs in its own UoW, so one handler failure cannot corrupt another handler's changes. A UoW opened *inside* an already-active one is different: it joins the outer transaction rather than getting its own (see [Nested Units of Work](#nested-units-of-work)).

### When the transaction actually opens

A Unit of Work opens no session when it starts. The session, and on a relational provider the real `BEGIN`, appears at the **first repository access**. An invocation that reaches no repository therefore runs no transaction and holds no pooled connection.

A handler can therefore call an external system without holding a transaction or a pooled connection. Put the call in a method that persists nothing, and the call costs only wall-clock time. When a method calls out *after* touching a repository, it holds row locks and a connection for the length of the call. `protean check` reports such a method as [HANDLER_PERSISTS_AND_CALLS_OUT](https://docs.proteanhq.com/dev/reference/fitness-functions/#handler-persists-and-calls-out). The check does not read `@use_case` methods and recognises only some calls as I/O. A clean report is therefore not proof that no method calls out after persisting (see [what the source checks cover](https://docs.proteanhq.com/dev/reference/cli/upgrade/#what-the-source-checks-cover)). For how to split such a method, and the recipe for a multi-facet sync, see [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md).

The guarantee is about the invocation rather than the method body. A handler carrying `idempotent=True` reads its processed-message marker before the body runs. With a DB-backed marker store, that read is a repository access, so the invocation opens a session before the body.

### Manual UoW

For scripts, data migrations, shell sessions, and tests, you can create a UoW explicitly. The code must run with the domain active, for example inside `with domain.domain_context():`:

```
from protean import UnitOfWork


def confirm_order(order_id):
    with UnitOfWork():
        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.confirm()
        repo.add(order)
        # Commit happens automatically when the block exits successfully
```

You can also use the imperative API:

```
def confirm_order_step_by_step(order_id):
    uow = UnitOfWork()
    uow.start()

    try:
        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.confirm()
        repo.add(order)
        uow.commit()
    except Exception:
        uow.rollback()
        raise
```

Note

The context manager form (`with UnitOfWork()`) is preferred. It commits on a normal exit and rolls back on an exception, so it never leaves a UoW open by mistake.

The outermost UoW's `commit()` and `rollback()` run under the domain context the UoW started in. Under another domain's context, they raise `TransactionError` before any step runs, and the UoW stays in progress. Leave the other domain's context, then commit or roll back. A nested UoW skips this check, because the outermost UoW commits and rolls back for it.

## `current_uow`

The active UoW is accessible anywhere through the `current_uow` context variable:

```
from protean import current_uow


def describe_saving() -> str:
    if current_uow and current_uow.in_progress:
        # A UoW is active, so changes will be committed when it exits
        return "changes wait for the commit"
    return "changes are saved at once"
```

This is a thread-local proxy backed by a context stack. The outermost `start()` (or `__enter__`) pushes its UoW onto the stack, and its `commit()` or `rollback()` pops it off. A nested UoW (one started while another is active) does not push onto the stack: it joins the outermost UoW, so `current_uow` keeps pointing at that one (see [Nested Units of Work](#nested-units-of-work)).

## Nested Units of Work

When you start a UnitOfWork while another is already active on the same context, the new UnitOfWork takes part in the outer one and opens no transaction of its own. Protean does not use savepoints, so the nested UoW joins the outermost UoW. It does not push onto the context stack, so every write, read, and event routes to the outermost UoW, and only that UoW commits or rolls back. A nested rollback rolls back the whole transaction.

```
def save_together(repo, a, b, c):
    with UnitOfWork():  # outermost: owns the transaction
        repo.add(a)
        with UnitOfWork():  # nested: joins the outer, does not commit on its own
            repo.add(b)
        repo.add(c)
        # a, b, and c all commit together when the outermost block exits,
        # and all roll back together if anything fails.
```

Nesting happens most often through composition: a command handler calls an application service (`@use_case`) inside its UoW. The application service then joins the handler's transaction and does not commit independently. That is intended, so the whole use case stays atomic.

### Why joining, not independent inner transactions

Protean **does not support independent inner transactions**: a nested UoW cannot commit or roll back on its own, and there is no savepoint to partially roll back to. Protean leaves them out on purpose, for three reasons.

Independent inner transactions are a real database tool. A savepoint lets an inner scope roll back on its own; a separate (suspend-and-new) transaction lets an inner scope commit even if the outer later rolls back. Protean's Unit of Work supports neither:

- **It is an infrastructure concern, not a domain one**: A savepoint or a sub-transaction is a persistence-layer mechanism. The domain-layer Unit of Work exists to keep one aggregate consistent for one use case, and the aggregate is the consistency boundary. Sub-transactions do not belong at that layer.
- **Uniformity across adapters**: Not every adapter can offer savepoints or sub-transactions: the Memory adapter has no savepoints and Elasticsearch has no transactions at all. Exposing savepoints would make a Unit of Work behave differently per adapter and break the "write once, run on any adapter" promise.
- **Simplicity, and it keeps your design honest**: There are no savepoint stacks or partial-rollback rules to reason about, because a Unit of Work is one transaction, all-or-nothing. And when you find yourself reaching for an inner transaction, it is usually a signal to re-examine the aggregate boundary rather than paper over it, which keeps the model sustainable as it grows.

Note that Protean does not *forbid* nesting. Raising an error would break legitimate composition, like an application service called from a command handler. A nested Unit of Work *joins* the outer one, so you get the correct single-transaction behavior automatically. You cannot express an independent inner commit. When you genuinely need the effect of an inner transaction, model it explicitly:

- for cross-aggregate coordination, raise a domain event and let a separate handler (in its own UoW) react;
- for a durable side-effect that must survive a rollback (an audit record, say), use the outbox or a write outside the UnitOfWork.

If a nested Unit of Work fails, the whole transaction rolls back at commit, even when your code catches the error. A common case is a handler that calls `domain.process(..., asynchronous=False)`, catches the exception the inner handler raised, and continues. When the outer block then ends normally, its commit rolls everything back and raises that same exception, so the caller sees the real cause. An explicit `nested_uow.rollback()` with no exception does the same and raises `TransactionError`. To avoid this, let the exception propagate, or do the work that can fail outside the outer Unit of Work.

See [ADR-0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md) for the rationale.

## What happens during commit

When the UoW commits (either at the end of a `with` block or via an explicit `uow.commit()` call) the following steps execute in order:

1. **Gather events**: The UoW walks its identity map and collects the domain events raised (via `self.raise_()`) on each aggregate that `add()` saved in this transaction. Events raised on an aggregate that was only read are not saved.
1. **Append to event store**: The UoW appends the events to the event store before the database commit. The event store is the source of truth for an event-sourced aggregate, so its append is the first durable write. See [ADR-0015](https://docs.proteanhq.com/dev/adr/0015-event-store-append-as-durable-anchor/index.md).
1. **Write outbox messages**: This step runs only when the outbox is on, which is when `server.default_subscription_type` is `"stream"` or `enable_outbox = true`. With the outbox off, the UoW writes no outbox rows. Each event is serialized and written to the outbox table as part of the same database transaction. The outbox ensures reliable delivery even if the broker is temporarily unavailable. Events inherit the current processing priority (normal or backfill). An asynchronous command submitted in the transaction gets a row here too when the server reads it from the broker, and the row keeps the priority of the command.
1. **Commit database sessions**: The UoW commits every open database session. Each provider's session is committed independently. If a commit fails, a `TransactionError` is raised with diagnostic `extra_info` (original exception, session names, event/message counts). The next section names the one case that does not raise.
1. **Publish to broker**: Any messages registered during the transaction (via `uow.register_message()`) are published to their designated broker.
1. **Dispatch sync handlers**: If `event_processing` is set to `"sync"`, the UoW dispatches each event to its registered event handlers immediately. The commit's writes, or after the failure the next section describes only its events, are already saved by then, so a handler's failure, `ExpectedVersionError` included, is raised as a `TransactionError` with the handler's exception as its `__cause__`. See [the 0.18 migration note](https://docs.proteanhq.com/dev/reference/migration/v0-18/#a-synchronous-event-handlers-version-conflict-no-longer-reruns-the-command).
1. **Clear events**: The UoW clears the events gathered in step 1 from their aggregates, so those events are not re-processed. An aggregate that was only read keeps its events on the instance.

### A stored append is the command's success

The memory and Message DB event stores commit each append on their own connection. A SQL event store with its own `database_uri` does the same. For an event-sourced aggregate on such a store, the append in step 2 is the command's success. A retry after that point would find the events already in the stream and apply the command a second time.

So a failure in steps 3 or 4 does not fail the commit. The UoW logs the failure as `uow.commit_failed`, rolls back the database sessions, and runs steps 5 to 7 as for any other commit. [`protean outbox reconcile`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/#protean-outbox-reconcile) rebuilds the outbox rows that the failed commit lost, for events inside its read limit and the outbox retention period. The server's startup sweep rebuilds them for the `default` provider only. For another provider, run the command with `--provider`.

A SQL event store that shares the `default` provider appends inside the UoW's transaction. A failed commit there rolls back the append as well, and the UoW raises `TransactionError`.

### No other database writes beside an event-sourced append

A UoW that appends an event-sourced aggregate's events to a store with its own connection refuses every other database write. A state-based aggregate, a projection and the processed-message marker of an `idempotent=True` handler are all such writes. A failed database commit would keep the events and lose those writes. The commit raises `IncorrectUsageError` before it appends the aggregate's events, and the message names each write:

```
Event-sourced aggregate `Account` cannot commit in the same Unit of Work as
other database writes: aggregate `Customer`. ...
```

Commit each change in its own UoW, and connect the two with a domain event. Reads and writes made through `outside_uow()` do not count. The UoW does not track an aggregate saved that way, and it does not store the events that aggregate raised. A SQL event store that shares `default` commits the event-sourced aggregate's events together with the other writes on `default`, so it accepts both in one UoW. Writes on another provider commit in their own transaction after `default`.

`protean check` reports [`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write) for one run of a handler method that adds an event-sourced aggregate and also adds a state-based aggregate or a projection.

## Rollback semantics

When an exception is raised inside a UoW block:

- **Context manager form** (`with UnitOfWork()`): The `__exit__` method detects the exception, calls `rollback()`, and re-raises the original exception. No partial state is committed.
- **If commit itself fails**: The UoW rolls back all sessions and raises a `TransactionError` wrapping the original exception. An event-sourced aggregate's events already stored on their own connection are the exception, as the section on a stored append describes.
- **Rollback scope**: Rollback reverses the database session changes. Events that were gathered but not yet committed are discarded. The identity map and message queue are cleared.
- **Saved objects**: On a provider with transactions or simulated transactions, a rollback puts back what each save in the block changed on the aggregate and its child entities. Their new, changed and destroyed flags and their pending child changes go back to the values from before the first save. The aggregate loses the save's fact event. A `repo.add()` of the same object then writes every change again. Field values the save wrote stay on the objects: the `auto_now`, `auto_now_add` and `timestamp(on="save")` stamps and the enricher writes. On a provider without transactions, the write is already stored, and the objects keep the state the save gave them.

```
from protean import UnitOfWork
from protean.exceptions import ValidationError


def try_to_confirm_order(order_id):
    try:
        with UnitOfWork():
            repo = domain.repository_for(Order)
            order = repo.get(order_id)
            order.confirm()  # May raise ValidationError
            repo.add(order)
            # If confirm() or add() raises, rollback happens automatically
    except ValidationError:
        # The UoW has already rolled back, no partial state was committed
        ...
```

## The identity map

The UoW maintains an **identity map**: one instance of each aggregate that it has loaded or saved during the current transaction. The identity map serves three purposes:

1. **One instance per aggregate**: Inside a UoW, a `get()` or a query that finds an aggregate already in the map returns that same instance, with any changes made to it since. Two copies of one aggregate would each count from the stored version, so saving the second would fail with `ExpectedVersionError`. The identity map in SQLAlchemy's session and in Hibernate also returns the one instance it already holds. A second `get()` does not throw away unsaved changes. To abandon a change, raise an exception so the UoW rolls back. To read the stored state, read the aggregate in a new UoW.
1. **Event collection**: At commit time, the UoW walks the identity map to gather the events raised by the aggregates that `add()` saved. An aggregate's events are saved only when it is passed to `add()`. Its field changes are saved only through `add()`, so an event saved without it would record a change that never reached the database. For an event-sourced aggregate, `add()` also raises the aggregate's fact event. Events raised on an aggregate that was only read are not saved at commit, and the UoW logs nothing about them. Removing an aggregate with `_dao.delete()` does not save its events either.

Call `add()` after the last change. `add()` writes the aggregate as it is at that moment. If a method changes the aggregate after `add()`, call `add()` again. Otherwise the UoW does not write the change, but still saves the event raised with it at commit. An `add()` writes nothing for an aggregate with no pending events and no change since it was read, so the UoW does not save an event raised after that `add()`.

1. **Per-provider tracking**: Aggregates are grouped by their database provider, so the UoW can commit each provider's session independently.

## One transaction, one aggregate

**Never enclose updates to multiple aggregates in a single Unit of Work.** Aggregates are consistency boundaries. Each transaction should modify at most one aggregate.

Cross-aggregate state changes are coordinated through domain events and eventual consistency:

- **Step 1:** A command handler mutates and persists Aggregate A. The UoW commits the changes and dispatches the events raised by Aggregate A.
- **Step 2:** An event handler (running in its own UoW) reacts to the event, loads Aggregate B, mutates it, and persists the changes.

With this pattern, each aggregate is always persisted in its own transaction. A failed transaction therefore cannot leave one aggregate partly updated.

## Multi-provider sessions

When your domain uses multiple database providers (e.g., PostgreSQL for transactional data, Elasticsearch for search), the UoW manages a separate session for each provider. At commit time, each provider's session is committed independently. This means that a failure in one provider's commit does not roll back another provider's already-committed changes.

## Database transaction capabilities

The UoW relies on the underlying database provider's transaction support.

- **Full transactions** (e.g., PostgreSQL, SQLite): Changes are atomic, commit succeeds entirely or rolls back entirely.
- **Simulated transactions** (e.g., Memory adapter in tests): Rollback discards the UoW's changes, and only commit writes them to the store. Commit and rollback hold only within one process, and nothing is durable. A debug-level log message notes this limitation.
- **No transaction support**: The UoW logs a warning and proceeds. Changes are persisted but not guaranteed to be atomic.

## Optimistic concurrency

When the event store detects a version conflict during commit (another transaction modified the same aggregate stream), the UoW raises an `ExpectedVersionError`. This is Protean's optimistic concurrency mechanism. The first writer wins, and subsequent writers must retry with the latest version.

In a `@handle` method (on a command handler or an event handler) that is not nested in another Unit of Work, the framework **automatically retries** `ExpectedVersionError` with exponential backoff. Each retry runs in a new `UnitOfWork`, so the handler re-reads the aggregate at the latest version. Most version conflicts in a handler resolve this way without any manual intervention.

A handler that runs inside an outer `UnitOfWork` does not retry. This happens when another handler or an application service processes a command synchronously, or when your code opens a `UnitOfWork` around `domain.process()`. The handler's `UnitOfWork` joins the outer one, so the failed attempt has already marked the outer transaction for rollback. The conflict propagates instead. When the outermost caller is a `@handle` handler with version retry on, that handler re-runs the whole chain in a fresh `UnitOfWork`. An application service, a process manager or your own `UnitOfWork` has no retry, so its caller receives the `ExpectedVersionError`. For details, see [Version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry).

For application services or direct `UnitOfWork` usage, you must handle `ExpectedVersionError` yourself. See [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md) for the three conflict categories and how to respond to each.

## Errors during commit

If the database commit fails for reasons other than version conflicts on the commit's own writes, the UoW raises a `TransactionError` with diagnostic information. An event-sourced aggregate on a store with its own connection is the exception. The UoW logs a failed database commit after its append and finishes the commit, as [A stored append is the command's success](#a-stored-append-is-the-commands-success) describes. A version conflict raised by a synchronous event handler also arrives as a `TransactionError`, with the `ExpectedVersionError` as its `__cause__`:

```
from protean.exceptions import TransactionError


def save_order(order):
    try:
        with UnitOfWork():
            domain.repository_for(Order).add(order)
    except TransactionError as exc:
        # exc.extra_info contains:
        #   - original_exception: exception class name
        #   - original_message: error message
        #   - sessions: list of provider names involved
        #   - events_count: number of events that were pending
        #   - messages_count: number of broker messages pending
        return exc.extra_info
    return None
```

______________________________________________________________________

See also

**Related guides:**

- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Save and update aggregates through repositories.
- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): Each handler method runs within an implicit Unit of Work.
- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): Use `@use_case` for automatic Unit of Work management.

**Error handling:**

- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry): Automatic version conflict retry in async handlers.
- [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md): Classify version conflicts by business meaning.
