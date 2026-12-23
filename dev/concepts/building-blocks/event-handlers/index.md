# Event Handlers

Event handlers react to [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md) with work that runs *after* a state change. That work includes orchestrating side effects, issuing commands to other [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md), sending notifications, and triggering downstream processes.

Event handlers follow a fire-and-forget pattern. They consume events asynchronously by default, they do not return values, and the code that raised the original event has no knowledge of which handlers will respond.

## Facts

### Event handlers declare an aggregate or a stream category.

An event handler declares `part_of` or `stream_category`, or registration fails. `part_of` names the aggregate the handler belongs to, and that aggregate's stream category becomes the handler's default stream category. The handler is then part of that aggregate's boundary. `stream_category` sets the category directly. With an `event_store` subscription, the default, `$all` subscribes the handler to every stream. A `stream` subscription reads `$all` as a literal Redis stream name and receives no events. See [subscription types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md).

### Event handlers process events asynchronously by default.

With the default `event_processing = "async"`, the aggregate that raised the event does not wait for the handler to finish. It commits its own transaction and moves on. The server engine delivers the event to the handler later, through a subscription.

With `event_processing = "sync"`, the Unit of Work runs the handlers in the same process right after it commits. See [`event_processing`](https://docs.proteanhq.com/dev/reference/configuration/#event_processing).

### Event handlers do not return values.

An event can have several handlers, and in the default async mode no caller waits for them. Handlers perform their work and either succeed silently or raise errors for the infrastructure to manage.

### Each handler method processes one event type.

A handler class can contain multiple methods, but each method is bound to exactly one event type through a decorator. This keeps each piece of reaction logic focused and independently testable.

### Event handlers change other aggregates through commands.

Protean expects an event handler to react to the events of its own aggregate. When another aggregate must change, the handler issues a command, and that aggregate's command handler does the write. A handler that reacts to another aggregate cluster's event couples the two aggregates, and `protean check` reports it as `EVENT_HANDLER_FOREIGN_EVENT`, a warning. The [Stream category](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#stream-category) section of the guide shows the setup. For a flow of several steps across aggregates, use a [process manager](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md).

### Event handlers run within a Unit of Work.

Each handler method executes inside its own Unit of Work. If the handler modifies an aggregate and persists it through a [repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md), all changes are committed atomically. If an error occurs, the transaction is rolled back.

### Event handlers enable eventual consistency.

When a business process spans multiple aggregates, each aggregate commits in its own transaction. An event handler reacts to one aggregate's event and issues a command, and the next aggregate changes in a later transaction. No single transaction locks several aggregates.

### Event handlers coordinate side effects.

Event handlers also run the work that follows a domain event outside the domain model. That work includes sending emails, updating caches, calling external APIs, writing audit logs, and publishing messages to downstream systems.

A single handler method either persists or talks to an external system, never both. The method runs inside a Unit of Work, so an external call after a repository access holds the transaction open for the length of that call. Split the two: a persisting method raises an event, and a calling method handles it. See [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md).

## Event Handlers vs. Related Elements

| Aspect          | Event Handler                              | Projector                    | Subscriber                                  | Query Handler          |
| --------------- | ------------------------------------------ | ---------------------------- | ------------------------------------------- | ---------------------- |
| **Purpose**     | Side effects, commands to other aggregates | Maintain read models         | Anti-corruption layer for external messages | Structured read access |
| **Consumes**    | Domain events                              | Domain events                | Raw `dict` payloads                         | Queries (synchronous)  |
| **Source**      | Internal event store                       | Internal event store         | External message broker                     | `domain.dispatch()`    |
| **Association** | `part_of` (aggregate)                      | `projector_for` (projection) | `stream` (broker stream)                    | `part_of` (projection) |
| **Dispatch**    | `@handle(EventClass)`                      | `@on(EventClass)`            | `__call__(payload)`                         | `@read(QueryClass)`    |
| **Returns**     | Nothing                                    | Nothing                      | Nothing                                     | Always returns data    |
| **UoW**         | Yes (per handler method)                   | Yes (per handler method)     | Only with `idempotent=True`                 | No                     |

## Best Practices

### Keep handlers idempotent.

Events may be delivered more than once, during retries, resubscriptions, or infrastructure recovery. A well-designed handler produces the same outcome whether it processes an event once or multiple times.

### Handle errors gracefully.

Event handlers can define error-handling logic for when processing fails. Unhandled exceptions should not silently disappear; they should be logged, retried, or routed to a dead-letter mechanism so operators can investigate.

### Avoid mixing aggregate responsibilities.

A single handler method should concern itself with one aggregate's state. If you find a handler method loading and modifying two different aggregates, issue a command to the second aggregate and let its command handler do the write.

______________________________________________________________________

## Next steps

For practical details on defining and using event handlers in Protean, see the guide:

- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Defining handlers, configuration options, error handling, and subscription setup.

For design guidance:

- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Ensuring handlers produce correct results even when events are delivered more than once.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping handlers thin by delegating to domain logic.
