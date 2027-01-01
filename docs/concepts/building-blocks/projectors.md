# Projectors

A projector is a specialized [event handler](./event-handlers.md) whose sole
job is to maintain a [projection](./projections.md). It listens to
[domain events](./events.md) from one or more [aggregates](./aggregates.md)
and translates each event into the appropriate create, update, or delete
operation on a projection record.

Projectors update the read side of a CQRS architecture from the events the
write side raises. They ensure that projections stay consistent with the domain
state as events flow through the system.

## Facts

### Projectors are always associated with a projection. { data-toc-label="Linked to Projection" }

Every projector declares the projection it maintains. This explicit
association makes the relationship between the event consumer and the read
model it produces clear and traceable.

### Projectors listen to events from one or more aggregates. { data-toc-label="Multiple Aggregates" }

A projector can subscribe to event streams from multiple aggregates. A single
projection can then incorporate data from across the domain. For example, a
dashboard view can combine order, customer, and product data.

### Projectors use a handler decorator to process events. { data-toc-label="Handler Decorator" }

Each method in a projector is bound to a specific event type through a
decorator. When an event of that type is received, the corresponding method
is invoked to update the projection.

### Projectors can subscribe to multiple stream categories. { data-toc-label="Stream Categories" }

Beyond subscribing to individual aggregate streams, a projector can listen
to entire stream categories. This is useful when a projection needs to track
a broad set of events across many instances of an aggregate type.

### Projectors keep projections consistent with domain state. { data-toc-label="Consistency" }

As domain events are emitted by aggregates and persisted to the event store,
projectors consume those events (typically asynchronously) and apply the
corresponding changes to their projection. The projection is eventually
consistent with the write-side state.

With `event_processing = "async"`, the steps run in this order:

```mermaid
sequenceDiagram
  autonumber
  Aggregate->>Event Store: Persist event
  Event Store-->>Engine: New event available
  Engine->>Engine: Match event to subscribed projectors
  Engine->>Projector: Invoke @on handler (within UoW)
  Projector->>Repository: Load/create projection record
  Projector->>Repository: Persist updated projection
  Note over Projector,Repository: UoW commits atomically
```

### Projectors run each handler method in a Unit of Work. { data-toc-label="Transactions" }

On a database with transactions, the writes of one method commit together when the method
returns, and none of them is saved when it raises. A cache saves each record as soon as the
method adds it, and the record stays when the method raises later. The
[subscription](../async-processing/subscriptions.md) decides whether a failed event runs
again.

### Projectors are similar to event handlers but target projections. { data-toc-label="vs. Event Handlers" }

Both projectors and event handlers consume domain events. The difference is
intent: event handlers orchestrate side effects and cross-aggregate
coordination, while projectors exist solely to build and maintain read models.
This distinction keeps the read-side logic separate from the reactive
domain logic.

## Best Practices

### Keep projection logic idempotent. { data-toc-label="Idempotency" }

Events may be replayed during recovery, resubscription, or catch-up
processing. A projector should produce the same projection state whether it
processes an event once or multiple times.

Delivery is at least once. The outbox publishes a message again when the process stops
right after it published the message. A broker delivers a message again when the process
stops after the projection was saved and before the message was acknowledged. Each copy
carries the same message id. A method that adds to a total counts the event twice, and a
method that sets the total gives the same result both times.

### Look for the record before you create it. { #concurrent-creates data-toc-label="Concurrent Creates" }

Two runs of a handler can process events for the same new record at the same time. Both
find no record, and both try to create one. On a database with a primary key, the second
commit fails with `TransactionError`. When the handler looks for the record first, a
second run of the method finds the record and updates it.

### Handle event ordering carefully. { data-toc-label="Ordering" }

Projections often depend on events arriving in the correct order. An
"OrderShipped" event makes no sense without the preceding "OrderPlaced." Design
projectors to handle ordering constraints, and be aware that cross-aggregate
events may not have a guaranteed global order.

[Sequential processing](../../reference/server/sequential-by.md) orders the events of one
stream category that share a value. Events from two categories still have no fixed order.

### Design projections for specific query needs. { data-toc-label="Purpose-built" }

Resist the temptation to build a general-purpose projection that serves every
possible query. Each projection should be tailored to a specific read
use-case. Multiple small, focused projections are easier to maintain and
perform better than a single monolithic one.

---

## Next steps

For practical details on defining and using projectors in Protean, see the guide:

- [Projectors](../../guides/consume-state/projectors.md): Define a projector, read from several aggregates, handle repeated and late events, and test it.

For design guidance:

- [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md): Ensuring projectors produce correct results even when events are replayed.
