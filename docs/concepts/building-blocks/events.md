# Events

## Why Events?

When an `Order` is placed, the system must reserve inventory, notify the
customer, update analytics, and trigger billing. If the order aggregate calls
all these services directly, it becomes tightly coupled to every downstream
concern, and any failure in notification or analytics can block the
order itself.

Domain events decouple the *thing that happened* from the *reactions to it*.
The `Order` aggregate records the fact that an `OrderPlaced` event occurred.
Other parts of the system (event handlers, projectors, subscribers)
independently react to that fact. The aggregate doesn't know or care who is
listening. This makes the system easier to extend (add a new reaction without
touching the aggregate), more resilient (a failed handler doesn't block the
command), and auditable (events form a complete history of what happened and
when).

Domain events are immutable facts that indicate a state change in the
business domain. Each event records a meaningful change in an aggregate's
state. The parts of the system that consume these events use them to stay
consistent with the aggregate.

## Facts

### Events are always associated with aggregates. { data-toc-label="Linked to Aggregates" }
An event is always associated to the aggregate that emits it. Events of an
event type are emitted to the aggregate stream that the event type is
associated with.

### Events are essentially Data Transfer Objects (DTO). { data-toc-label="Data Transfer Objects" }
They can only hold simple fields and Value Objects.

### Events are named using past-tense verbs. { data-toc-label="Named in Past-Tense" }
Events should be named in past tense, because we observe domain events _after
the fact_. `StockDepleted` is a better choice than the imperative
`DepleteStock` as an event name.

### Events contain only necessary information. { data-toc-label="Minimal" }
Events should only include the data necessary to describe the change that
occurred. This keeps them lightweight and focused.

### Events are immutable. { data-toc-label="Immutable" }
Once created, events cannot be changed. They are a factual record of something
that has occurred in the past within the domain, and a snapshot of the domain
state at that point in time.

An assignment to a field raises `IncorrectUsageError`. So does an in-place change
to a list, dict or set that the event holds, such as `append()`.
[In-place changes](../../reference/fields/container-fields.md#in-place-changes)
states which nested values refuse changes.

### Events communicate state changes. { data-toc-label="Propagate State Change" }
Events inform other parts of the system about significant state changes in
aggregates, ensuring all interested components can respond appropriately.

### Events act as API contracts. { data-toc-label="Act as API Contracts" }

Events define a clear and consistent structure for data that is shared
between different components of the system. This promotes system-wide
interoperability and integration between components.

### Events help preserve context boundaries. { data-toc-label="Sync across Boundaries" }

Events propagate information across bounded contexts, thus helping to
sync changes throughout the application domain. This allows each domain
to be modeled in the architecture pattern that is most appropriate for its
use case.

Inside a domain, an event carries the metadata that Protean needs for event sourcing and
tracing. Another system would have to learn that structure to read the event.
[CloudEvents](https://cloudevents.io/) is a standard event format that other systems can
read. Protean converts an event to a CloudEvent, and back, at the boundary of the
domain, so the domain model stays the same.
[CloudEvents Interoperability](../../guides/consume-state/cloudevents.md) shows how.

### Events enable decoupled communication. { data-toc-label="Decouple services" }
Systems and components communicate through events, reducing direct dependencies
and fostering a more modular architecture.

Events, thus, can be used as a mechanism to implement eventual consistency,
within and across bounded contexts. This promotes loose coupling by decoupling
the producer (e.g., an aggregate that raises an event) from the consumers
(e.g., various components that handle the event).

When bounded contexts communicate through events, you need no two-phase commits
(global transactions) across them. Each transaction then performs better on
its own.

## Structure

### Events have **metadata**. { data-toc-label="Metadata" }
Protean adds metadata such as timestamps, unique event identifiers, and version
numbers to each event, so consumers can track and process events precisely.

### Enrichers add metadata of your own. { data-toc-label="Enrichers" }
A reader of an event often needs to know who made the change, or for which tenant.
Those values describe the request, and the business fact is the same without them.
Protean keeps them out of the payload, in `metadata.extensions`, a dict that your
application fills.

An event enricher is a function that you register on the domain. `raise_()` calls it
with the event and the aggregate, before it adds the event to the aggregate. A
command enricher takes only the command. `domain.process()` calls it before it stores
the command. An enricher can read the payload. The message id and the stream name in
the metadata are still `None` at that point. `extensions` is empty when no enricher
adds a value.

[Message Enrichment](../../guides/domain-behavior/message-enrichment.md) shows how to
write one. The [pattern page](../../patterns/message-enrichment.md) discusses what
belongs in the metadata.

### Events are **versioned**. { data-toc-label="Versioning" }
Each event carries a schema version number, so producers and consumers can
manage compatibility as the event's structure changes.

### Upcasters convert old events when Protean reads them. { #upcasters data-toc-label="Upcasting" }
The event store keeps every event in the schema it was written with, and the event class
changes over time. An upcaster is a class that converts a stored payload from one version
to a later one. When a payload is several versions old, Protean runs the upcasters in
order. An event at the current version goes through no upcaster.

`@apply` methods, event handlers and projectors then receive only the current schema. They
need no check for a missing field, and the domain needs no event class for each old
version. The same holds when Protean replays the stored events, to load an event-sourced
aggregate or to rebuild a projection.

The event store keeps the original payload. A snapshot does not go through upcasters, and
[Snapshots and schema changes](../../guides/change-state/snapshots.md#snapshots-and-schema-changes)
states what happens to one.

[Event Upcasting](../../guides/consume-state/event-upcasting.md) shows how to write an
upcaster, and [Event Upcasting Internals](../internals/event-upcasting.md) shows how
Protean builds and runs the chain.

### Events are **timestamped**. { data-toc-label="Timestamp" }
Each event carries a timestamp indicating when the event occurred, which is
crucial for tracking and ordering events chronologically.

### Events are identifiable uniquely.  { data-toc-label="Identifiers" }
Each event carries a structured unique identifier that indicates the origin of
the event and the unique identity of the aggregate that generated the event.

### Events are written into streams.  { data-toc-label="Event Streams" }
Events are written to and read from streams. Review the section on
[Streams](../foundations/streams.md) for a detailed explanation.

The metadata of each event holds a `sequence_id`. Within the stream of one aggregate
object, it follows the order in which the aggregate raised the events.

## Event Types

Events are categorized into two different types based on their purpose and the
kind of information they carry.

### Delta Events

Delta events capture incremental changes that have occurred in the state of
an aggregate. They provide detailed information about the specific
modifications made, allowing systems to apply only the necessary updates.

Delta type events record precise changes, such as  attribute updates or
modifications to collections within an aggregate. By focusing on incremental
changes, Delta Events enable efficient updates and reduce the overhead
associated with processing entire aggregates.

Delta events are a good choice when composing internal state via Event Sourcing
or notifying external consumers of selected events, like `LowInventoryAlert`.
They are also appropriate for composing a custom projection of the state based
on events (for example in Command Query Responsibility Segregation).

#### Multiple Event Types

Aggregates usually emit events of multiple delta event types. Each event
is individually associated with the aggregate.

### Fact Events

A fact event encloses the entire state of the aggregate at that specific point
in time. It contains all of the attributes and values necessary to completely
describe the fact in the context of your business.

A fact event is similar to a row in a database: a complete set of data
pertaining to the row at that point in time.

Fact events enable a pattern known as **Event-carried State Transfer**. With
these events, consumers do not have to build up the state themselves from
multiple delta event types, which can be risky and error-prone, especially as
data schemas evolve and change over time. Instead, they rely on the owning
service to compute and produce a fully detailed fact event.

Protean writes fact events to a stream of their own. Internal consumers can
subscribe to the delta events, and external consumers can subscribe to the
complete state.

## Synchronous and asynchronous processing

The [`event_processing`](../../reference/configuration/index.md#event_processing)
setting of the domain decides when event handlers run. In both modes, the
aggregate's transaction commits first, and each handler then runs in a Unit of Work
of its own. A failed handler therefore never undoes the change that raised the
event.

### Synchronous handlers run in the same process. { data-toc-label="Synchronous" }

The Unit of Work calls the event handlers right after it commits, and the caller
waits until every handler has finished. Outside a Unit of Work, a repository's
`add()` commits by itself, so the handlers finish before `add()` returns. Inside
one, such as in a command handler, `add()` returns first. The handlers run when the
outermost Unit of Work commits.

When a handler fails, the caller gets a `TransactionError`, and the change stays
saved.

```mermaid
sequenceDiagram
    autonumber
    Aggregate->>Aggregate: Raise event
    Unit of Work->>Event Store: Store event (asynchronous=False)
    Unit of Work->>Unit of Work: Commit
    Unit of Work->>Event Handler: Process event
    Event Handler->>Event Handler: Handle event
    Event Handler-->>Unit of Work: Return
    Unit of Work-->>Client: Continue execution
```

Synchronous processing suits these cases:

- The caller needs to see the result of the handlers as soon as the commit returns.
- The handlers do essential work that must finish before the caller continues.

### Asynchronous handlers run on the Protean server. { data-toc-label="Asynchronous" }

The Unit of Work stores the event and returns. A background worker, the Protean
server, reads the event later and calls the handlers. The diagram shows the
default subscription, which reads from the event store:

```mermaid
sequenceDiagram
    autonumber
    Aggregate->>Aggregate: Raise event
    Unit of Work->>Event Store: Store event (asynchronous=True)
    Unit of Work->>Unit of Work: Commit
    Unit of Work-->>Client: Continue execution

    Note over Protean Server: Later, in another process

    Protean Server->>Event Store: Poll for new events
    Event Store-->>Protean Server: Return event
    Protean Server->>Event Handler: Process event
    Event Handler->>Event Handler: Handle event
    Protean Server->>Event Store: Update processed position
```

This subscription skips an event stored with `asynchronous=False`, because the
Unit of Work calls the handlers of that event itself. [Engine Architecture](../async-processing/engine.md)
explains how the server creates subscriptions and calls handlers.

Asynchronous processing suits these cases:

- The caller has to respond before the handlers finish.
- The handlers take a long time.
- Several background workers share the load.
- The system follows an event-driven or reactive architecture.

### Commands have the same two modes. { data-toc-label="Commands" }

The [`command_processing`](../../reference/configuration/index.md#command_processing)
setting decides when command handlers run. The `asynchronous` argument of
`domain.process()` overrides the setting for one command.

### An event goes from the aggregate to its handlers. { data-toc-label="End-to-End Flow" }

This example defines an event, raises it from an aggregate and handles it in an
event handler:

```python
--8<-- "guides/domain-definition/events/009/domain.py:full"
```

`order.place()` raises `OrderPlaced` and collects it in `order._events`. When a
repository or a Unit of Work persists the aggregate, Protean hands the event to
`OrderPlacedNotification`, in the mode that `event_processing` sets.

## Persistence

### Events are stored in an Event Store. { data-toc-label="Event Store" }
Events are often persisted in an Event Store, which acts as an append-only
log of all events, ensuring a reliable history of changes.

### Events support Event Sourcing. { data-toc-label="Event Sourcing" }
In Event Sourcing, the state of a domain entity is reconstructed by replaying
the sequence of events from the Event Store, ensuring a complete and accurate
history.

### Events are part of the transaction boundary. { data-toc-label="Transactions" }
Events are typically included in the transaction boundary, so they are
published only if the transaction is successful. In a domain with an
[outbox](../async-processing/outbox.md), the commit stores an outbox row for each
event with the aggregate's change. The Protean server publishes the row to the
message broker later.

### Events trigger side effects. { data-toc-label="Side Effects" }
Events often lead to side effects, such as updating read models, triggering
workflows, or invoking external systems. These side effects are managed by
[event handlers](./event-handlers.md) and [projectors](./projectors.md).

### Events can be used to build local state in a different bounded context. { data-toc-label="Read-only Models" }
Other bounded contexts should listen to the events they are interested in and
construct read-only structures within themselves. They use those structures to
make decisions later. A receiver should not query the current state from the
sender because the sender's state could have already mutated.

---

## Next steps

For practical details on defining and using events in Protean, see the guides:

- [Events](../../guides/domain-definition/events.md): Defining events, setting when their handlers run, reading the payload and versioning.
- [Raising Events](../../guides/domain-behavior/raising-events.md): Raising events from aggregates and entities, storing them, and changing an event-sourced aggregate.
- [Message Enrichment](../../guides/domain-behavior/message-enrichment.md): Adding metadata to every event and command.
- [Event Handlers](../../guides/consume-state/event-handlers.md): Consuming events and performing side effects.

For design guidance:

- [Design Events for Consumers](../../patterns/design-events-for-consumers.md): Structuring events so consumers can process them reliably.
- [Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md): Using fact events for cross-context communication.
- [Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md): Managing event schema changes over time.
