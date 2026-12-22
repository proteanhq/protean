# Event Handlers

Event handlers react to [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md) with work that runs *after* a state change. That work includes orchestrating side effects, syncing state across [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md), sending notifications, and triggering downstream processes.

Event handlers follow a fire-and-forget pattern. They consume events asynchronously, they do not return values, and the code that raised the original event has no knowledge of which handlers will respond. This decoupling is what makes event-driven architectures flexible and evolvable.

## Facts

### Event handlers are always associated with an aggregate.

Every event handler declares the aggregate it belongs to. Protean uses this aggregate to pick the stream of events the handler subscribes to by default. The handler is also part of that aggregate's boundary.

### Event handlers process events asynchronously.

Event handlers are designed for asynchronous processing. The aggregate that raised the event does not wait for the handler to finish. It commits its own transaction and moves on. The handler picks up the event later, typically through the server engine's subscription mechanism.

### Event handlers do not return values.

Because handlers run asynchronously and an event can have multiple handlers, there is no caller waiting for a result. Handlers perform their work and either succeed silently or raise errors for the infrastructure to manage.

### Each handler method processes one event type.

A handler class can contain multiple methods, but each method is bound to exactly one event type through a decorator. This keeps each piece of reaction logic focused and independently testable.

### Event handlers can listen across aggregate boundaries.

While an event handler is associated with one aggregate, it can subscribe to events from *other* aggregates by specifying a source stream or stream category. This is the primary mechanism for eventual consistency. One aggregate reacts to changes in another without direct coupling.

### Event handlers run within a Unit of Work.

Each handler method executes inside its own Unit of Work. If the handler modifies an aggregate and persists it through a [repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md), all changes are committed atomically. If an error occurs, the transaction is rolled back.

### Event handlers enable eventual consistency.

When a business process spans multiple aggregates, event handlers are the mechanism that propagates changes from one aggregate to another. Instead of a single transaction that locks multiple aggregates, each aggregate commits independently and event handlers bridge the gap asynchronously.

### Event handlers coordinate side effects.

Beyond cross-aggregate state synchronization, event handlers run the work that follows a domain event. That work includes sending emails, updating caches, calling external APIs, writing audit logs, and publishing messages to downstream systems.

A single handler method either persists or talks to an external system, never both. The method runs inside a Unit of Work, so an external call after a repository access holds the transaction open for the length of that call. Split the two: a persisting method raises an event, and a calling method handles it. See [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md).

## Event Handlers vs. Related Elements

| Aspect          | Event Handler                      | Projector                    | Subscriber                                  | Query Handler          |
| --------------- | ---------------------------------- | ---------------------------- | ------------------------------------------- | ---------------------- |
| **Purpose**     | Side effects, cross-aggregate sync | Maintain read models         | Anti-corruption layer for external messages | Structured read access |
| **Consumes**    | Domain events                      | Domain events                | Raw `dict` payloads                         | Queries (synchronous)  |
| **Source**      | Internal event store               | Internal event store         | External message broker                     | `domain.dispatch()`    |
| **Association** | `part_of` (aggregate)              | `projector_for` (projection) | `stream` (broker stream)                    | `part_of` (projection) |
| **Returns**     | Nothing                            | Nothing                      | Nothing                                     | Always returns data    |
| **UoW**         | Yes (per handler method)           | Yes (per handler method)     | Only with `idempotent=True`                 | No                     |

## Best Practices

### Keep handlers idempotent.

Events may be delivered more than once, during retries, resubscriptions, or infrastructure recovery. A well-designed handler produces the same outcome whether it processes an event once or multiple times.

### Handle errors gracefully.

Event handlers can define error-handling logic for when processing fails. Unhandled exceptions should not silently disappear; they should be logged, retried, or routed to a dead-letter mechanism so operators can investigate.

### Avoid mixing aggregate responsibilities.

A single handler method should concern itself with one aggregate's state. If you find a handler method loading and modifying two different aggregates, split the work into separate handlers or let the second aggregate react to its own event.

______________________________________________________________________

## Next steps

For practical details on defining and using event handlers in Protean, see the guide:

- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Defining handlers, configuration options, error handling, and subscription setup.

For design guidance:

- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Ensuring handlers produce correct results even when events are delivered more than once.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping handlers thin by delegating to domain logic.
