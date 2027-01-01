# Changing State

In DDD, changing the state of the system is a critical operation that is
carefully controlled and structured. This section outlines the principles and
practices that govern how state transitions occur within an application.

These principles keep your domain model consistent while your application
processes user-driven changes reliably and at scale.

## The Domain Model is protected

The Domain Model is not accessible by the external world.

The domain model represents the core business logic and rules of your
application. One of the foundational principles in DDD is that the domain model
is protected from direct access by external systems or layers. Because of this
encapsulation, the domain model stays pure, focused on business logic, and free
from concerns about external interactions.

Code outside the domain model should call it only through specific interfaces
built for business operations. That way, every call into the model is
controlled and follows the defined business rules.

*In Protean, these "interfaces" are aggregate methods named in line with the
ubiquitous language.*

## Only the Application Layer talks to the Domain Model

The application layer acts as the intermediary between the domain model and the
rest of the system. It is the only layer that can directly invoke changes on
the domain model. This separation of concerns means that the application layer
invokes the domain logic only through well-defined use cases.

The application layer changes at a different rate than the domain model, so
keeping the two apart makes your application easier to maintain and more
flexible. The separation also lets you test the domain model in isolation and
refactor the domain logic so that it evolves independently from other
system concerns.

## Application Layer encloses actions

The API layer often serves as the entry point for external requests. The API
layer captures user inputs or requests and invokes the appropriate actions
in the application layer.

By having the API layer delegate actions to the application layer, we maintain
a clear separation between external communication and internal processing.
With this delegation, external code cannot reach the domain model directly. The
application layer can also run validation, check authorization, and orchestrate
complex workflows before it calls the domain model.

There are two ways the external API layer can invoke the application layer:

### Use cases

Application services are a common pattern in DDD, serving as a facade for
business operations. When an API layer receives a request, it delegates the
operation to the appropriate application service, which then coordinates the
necessary actions to fulfill the request.

Application services enclose and encapsulate business use cases, that are
defined in the ubiquitous language. These use cases may or may not be reusable,
but every business use case has a 1-1 mapping with a use case in application
services.

Each application service is responsible for a specific set of related
operations. With this split, business logic is better organized and the
application layer is less complex overall.

### Commands

In systems that implement CQRS and Event Sourcing architecture patterns, the
separation between command (write) and query (read) models is a key principle.
When a user interacts with the system, the API captures their intent as a
command (an explicit request to perform a specific operation) and submits it to
the domain.

By capturing intent as commands, the system can ensure that each operation is
processed consistently, with a clear audit trail of how the system's state
evolves over time.

With this separation, the system can optimize write operations for changing its
state, while it processes queries separately and optimizes them for
reading data.

Each Command is processed by a handler method in a Command Handler element.

Once a command is submitted, it is processed by the command handler. Each
command handler method contains the logic necessary to interpret the command,
hydrate the relevant aggregate, and apply the appropriate changes to the domain
model.

Command handlers provide a clear and organized way to handle write operations.
By isolating command processing in dedicated handlers, the system remains
modular, with each handler focused on a specific aspect of the domain,
improving both maintainability and scalability.

## Application layer hydrates aggregates

The application layer retrieves (a.k.a hydrates) an aggregate from the
persistence store, and then persists it. If you use the Event Sourcing pattern,
the application layer uses an event store in place of the persistence store.

When a command is processed, the application layer hydrates the aggregate and
then invokes methods on the up-to-date aggregate.

## Aggregates mutate

Aggregates encapsulate business logic and ensure that all state transitions are
valid. When an aggregate receives input through a command, it evaluates the
request against its internal rules and invariants. If all conditions are met,
the aggregate mutates, changing its state accordingly.

In addition to mutating, aggregates can also raise events that represent
significant changes in the system. These events can be used to trigger other
processes or communicate state changes to external systems, leading to richer,
complex workflows.

## Application layer persists mutated aggregates

After the aggregate has mutated, the changes need to be persisted to ensure
that the system's state is durable and consistent. Repositories save aggregates
back to the persistence store or event store.

Repositories persist the changes and register the aggregate with the unit of
work. When the unit of work commits, it gathers the events the aggregate raised
and publishes them. These events are stored in the event store, providing a
detailed history of how the system's state has evolved over time.

## A Unit of Work commits the changes together

A Unit of Work (UoW) is the transaction around one use case. It commits an
aggregate, its events and the outbox rows of those events together, or it
commits none of them. This holds on one transactional database provider that also
holds the events.
[Several database providers](#several-database-providers) and
[A stored append is the command's success](#a-stored-append-is-the-commands-success)
describe the exceptions.

[Unit of Work](../../guides/change-state/unit-of-work.md) gives the steps to open
one and to handle its errors.

### Who opens a Unit of Work {#who-opens-a-unit-of-work}

Protean opens one around each of these:

- a handler method of a command handler, an event handler, a projector or a
  process manager
- a `@use_case` method of an application service
- the call to a subscriber with
  [`idempotent=True`](../../guides/consume-state/subscribers.md#idempotent-optional-default-false)
- a call to `repository.add()` while no Unit of Work is active, which commits as
  soon as the aggregate is written

A Unit of Work that starts while another one of the same domain is active
[joins it](#nested-units-of-work). In every other case each handler method has its
own, so the failure of one handler leaves the changes of another in place.

### When the transaction opens {#when-the-transaction-opens}

A Unit of Work opens no database session when it starts. The session, and on a
relational database the `BEGIN`, comes with the first repository access. A
handler that reaches no repository runs no transaction and holds no pooled
connection. [ADR-0031](../../adr/0031-handlers-persist-or-call-out.md)
relies on this for calls to external systems.

A handler with `idempotent=True` reads its processed-message marker before the
method body runs. When the markers are in a database, that read opens the
session.

### Nested Units of Work {#nested-units-of-work}

A Unit of Work that starts inside another one of the same domain joins the
outermost one. Its reads, writes and events go to the outermost Unit of Work, and
only that one commits or rolls back. The outermost `start()` or `with` puts its Unit of
Work on a context stack, and its `commit()` or `rollback()` takes it off. A nested one
adds nothing to the stack, so `current_uow` keeps returning the outermost one:

```python
--8<-- "guides/change-state/unit-of-work/001/domain.py:nested"
```

Nesting usually comes from composition. A command handler that calls a
`@use_case` method runs it in the handler's transaction, so the whole use case
stays atomic.

A nested Unit of Work opens no savepoint, so it cannot undo only its own
work. When it fails, the whole transaction rolls back, even when your code catches
the error. The commit of the outermost Unit of Work then raises the exception that
failed the nested one. After an explicit `rollback()` with no exception, it raises
`TransactionError`.
[ADR-0027](../../adr/0027-unit-of-work-is-a-real-transaction.md) gives the
reasons.

### What a commit does {#what-a-commit-does}

```mermaid
sequenceDiagram
    autonumber
    participant UoW as UnitOfWork
    participant IM as Identity Map
    participant OB as Outbox
    participant DB as Database Session(s)
    participant ES as Event Store
    participant BR as Broker
    participant EH as Event Handlers (sync)

    UoW->>IM: Gather events from aggregates saved by add()
    UoW->>ES: Append events to event store
    UoW->>OB: Write outbox rows (outbox on only)
    UoW->>DB: Commit database session(s)
    UoW->>BR: Publish messages to broker
    UoW->>EH: Dispatch to sync event handlers (if configured)
    UoW->>IM: Clear events from aggregates saved by add()
```

1. **Gather events**: The Unit of Work collects the events of each aggregate that
   `add()` saved in the transaction.

2. **Append to the event store**: The events go to the event store before the
   database commit. An event-sourced aggregate has no other record, so its append
   is the first durable write. See
   [ADR-0015](../../adr/0015-event-store-append-as-durable-anchor.md).

3. **Write outbox rows**: Each event gets one outbox row for the internal broker. An
   event with `published=True` gets one more row for each broker in
   `outbox.external_brokers`. The rows are saved in the same database transaction.
   This step runs only when the outbox is on, which is when
   `server.default_subscription_type` is `"stream"` or `enable_outbox` is `true`. The
   rows carry the current processing priority. An asynchronous command submitted in
   the transaction gets a row too when the server reads it from the broker, and that
   row keeps the priority of the command. The Unit of Work builds the rows before
   step 2 and saves them here. An error while it builds a row, such as an invalid
   `sequential_by` value, fails the commit before any event is appended, and reaches
   the caller unwrapped.

4. **Commit database sessions**: The session of each provider commits on its own.
   A failed database commit raises `TransactionError`, except after a
   [stored append](#a-stored-append-is-the-commands-success). Two errors reach the
   caller unwrapped: `ExpectedVersionError` for a version conflict, and
   `ConfigurationError` for a misconfigured event.

5. **Publish to the broker**: Messages registered with `uow.register_message()`
   go to their broker.

6. **Dispatch to sync handlers**: When `event_processing` is `"sync"`, the event
   handlers of each event run. The writes are stored by then, or only the events when
   the database commit failed after a stored append. A handler's failure,
   `ExpectedVersionError` included, therefore arrives as a `TransactionError` with the
   handler's exception as its `__cause__`. When two or more handler methods fail, the
   `__cause__` is an `ExceptionGroup` of their exceptions. See
   [Synchronous handlers](../../reference/guarantees.md#synchronous-handlers).

7. **Clear events**: The Unit of Work removes the gathered events from their
   aggregates. When a broker publish, a synchronous handler or a command deferred
   until after the commit fails, the commit raises before this step. The events then
   stay on the aggregates, although they are already stored.

### A stored append is the command's success {#a-stored-append-is-the-commands-success}

The memory and Message DB event stores commit each append on their own
connection. A SQL event store with its own `database_uri` does the same. For an
event-sourced aggregate on such a store, the append in step 2 is the command's
success. A retry after that point would find the events in the stream and apply the
command a second time.

A failure to save the outbox rows or to commit a database session therefore does not
fail the commit. The Unit of Work logs the failure as `uow.commit_failed`, rolls back
the database sessions, and runs steps 5 to 7.
[`protean outbox reconcile`](../../reference/cli/data/outbox.md#protean-outbox-reconcile)
rebuilds the outbox rows that the failed commit lost, for events inside its read
limit and the outbox retention period. The server's startup sweep rebuilds them
for the `default` provider only. For another provider, run the command with
`--provider`.

A SQL event store that shares the `default` provider appends inside the
transaction. A failed commit rolls back the append as well, and the Unit of Work
raises `TransactionError`, or `ExpectedVersionError` for a version conflict.

A state-based aggregate has its record in the database, so a failed database commit
fails its Unit of Work on every event store. When the event store commits on its own
connection, the events that it appended stay stored after that failure.

### No other database write beside an event-sourced append {#no-other-database-write-beside-an-event-sourced-append}

A failed database commit after a stored append would keep the events and lose every
other write. So a Unit of Work that appends an event-sourced aggregate's events to
a store with its own connection refuses other database writes. A state-based
aggregate, a projection and the processed-message marker of an `idempotent=True`
handler are such writes. The commit raises `IncorrectUsageError` before it appends
the aggregate's events, and the message names each write:

```text
Event-sourced aggregate `Account` cannot commit in the same Unit of Work as
other database writes: aggregate `Customer`. ...
```

Commit each change in its own Unit of Work, and connect the two with a domain
event. A write through `outside_uow()` does not count, because it is outside the
transaction.

A SQL event store that shares `default` commits the events together with the other
writes on `default`, so it accepts both in one Unit of Work. Writes on another
provider commit in their own transaction after `default`.

`protean check` reports
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](../../reference/fitness-functions.md#es-append-mixed-with-database-write)
for one run of a handler method that adds an event-sourced aggregate and also adds
a state-based aggregate or a projection. It also reports a subscriber with
`idempotent=True` that synchronously processes a command of an event-sourced
aggregate. The rule runs only when the event store commits on its own connection, so
it reports nothing for a SQL event store that shares `default`.

### What a rollback undoes {#what-a-rollback-undoes}

A rollback reverses the changes in the database sessions. It discards the registered
messages and the identity map, and it appends no event. The domain events that the
aggregate raised stay on the object, so a later `repo.add()` of the same object stores
them. On a provider without transactions, a write is stored as soon as it runs, and a
rollback keeps it.

On a provider with real or simulated transactions, a rollback also restores the
objects in memory, so that a `repo.add()` of the same object writes every change
again:

- The new, changed and destroyed flags of the aggregate and its child entities,
  and their pending child changes, go back to the values from before the first
  save.
- A state-based aggregate loses the fact event that the save raised. An
  event-sourced aggregate keeps it, so a repeated `add()` raises a second one and the
  commit stores both. When `add()` fails while it saves the child entities of a
  state-stored aggregate with `fact_events=True`, the aggregate holds no fact event
  for that save. A repeated `add()` that succeeds raises it.
- A change made after a save is kept.
- Field values that the save wrote stay on the objects. These are the
  `timestamp(on="save")` stamps and the values an enricher wrote.

### The identity map {#the-identity-map}

A Unit of Work keeps one instance of each aggregate that it loads or saves, in its
identity map.

A `get()` or a query that finds an aggregate in the map returns that instance, with
the changes made to it since. A
[temporal query](../architecture/event-sourcing.md#past-states), which is a `get()`
with `at_version` or `as_of`, returns a separate read-only instance instead.

Two copies of one aggregate would each count from the stored version, and saving the
second would fail with `ExpectedVersionError`.
[ADR-0046](../../adr/0046-one-aggregate-instance-per-unit-of-work.md) records this
decision. A second `get()` therefore keeps unsaved changes. To abandon a change, raise an
exception so that the Unit of Work rolls back. To read the stored state, read the
aggregate in a new Unit of Work.

The commit takes events only from the aggregates that `add()` saved. An event saved
without `add()` would record a change that never reached the database. Events raised
on an aggregate that was only read are not saved, and the Unit of Work logs nothing
about them. Removing an aggregate with `_dao.delete()` does not save its events
either.

`add()` writes the aggregate as it is at that moment, so call it after the last
change. When a method changes the aggregate after `add()`, call `add()` again.
Otherwise the commit saves the event and leaves out the change. An `add()` writes
nothing for an aggregate with no pending events and no change since it was read, so
the commit does not save an event raised after such an `add()`.

### One transaction, one aggregate {#one-transaction-one-aggregate}

A Unit of Work commits every aggregate that `add()` saved in it. When aggregates of
more than one class raise events in it, the commit logs this warning: "Multiple
aggregate types modified in a single UnitOfWork".

Change one aggregate in each Unit of Work.
[One Aggregate Per Transaction](../../patterns/one-aggregate-per-transaction.md)
shows how to split a change that spans several aggregates.

### Several database providers {#several-database-providers}

A domain can store its aggregates in several databases. The Unit of Work then keeps
a session for each provider and commits each one on its own. A failed commit on one
provider leaves the changes that another has already committed.

A commit is atomic only on a provider with transactions. The Unit of Work logs a
warning when it starts on a domain with a provider that has none, such as
Elasticsearch.
[Aggregate persistence](../../reference/guarantees.md#aggregate-persistence) lists
the guarantee of each adapter.

### Version conflicts {#version-conflicts}

Two transactions can load the same version of an aggregate and both change it. The
first to commit wins, and the second gets `ExpectedVersionError`. This is optimistic
concurrency control.
[Optimistic Concurrency as a Design Tool](../../patterns/optimistic-concurrency-as-design-tool.md)
sorts conflicts by their business meaning.
