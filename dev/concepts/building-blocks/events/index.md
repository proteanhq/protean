# Events

## Why Events?

When an `Order` is placed, the system must reserve inventory, notify the customer, update analytics, and trigger billing. If the order aggregate calls all these services directly, it becomes tightly coupled to every downstream concern, and any failure in notification or analytics can block the order itself.

Domain events decouple the *thing that happened* from the *reactions to it*. The `Order` aggregate records the fact that an `OrderPlaced` event occurred. Other parts of the system (event handlers, projectors, subscribers) independently react to that fact. The aggregate doesn't know or care who is listening. This makes the system easier to extend (add a new reaction without touching the aggregate), more resilient (a failed handler doesn't block the command), and auditable (events form a complete history of what happened and when).

Domain events are immutable facts that indicate a state change in the business domain. Each event records a meaningful change in an aggregate's state. The parts of the system that consume these events use them to stay consistent with the aggregate.

## Facts

### Events are always associated with aggregates.

An event is always associated to the aggregate that emits it. Events of an event type are emitted to the aggregate stream that the event type is associated with.

### Events are essentially Data Transfer Objects (DTO).

They can only hold simple fields and Value Objects.

### Events are named using past-tense verbs.

Events should be named in past tense, because we observe domain events *after the fact*. `StockDepleted` is a better choice than the imperative `DepleteStock` as an event name.

### Events contain only necessary information.

Events should only include the data necessary to describe the change that occurred. This keeps them lightweight and focused.

### Events are immutable.

Once created, events cannot be changed. They are a factual record of something that has occurred in the past within the domain.

### Events communicate state changes.

Events inform other parts of the system about significant state changes in aggregates, ensuring all interested components can respond appropriately.

### Events act as API contracts.

Events define a clear and consistent structure for data that is shared between different components of the system. This promotes system-wide interoperability and integration between components.

### Events help preserve context boundaries.

Events propagate information across bounded contexts, thus helping to sync changes throughout the application domain. This allows each domain to be modeled in the architecture pattern that is most appropriate for its use case.

### Events enable decoupled communication.

Systems and components communicate through events, reducing direct dependencies and fostering a more modular architecture.

Events, thus, can be used as a mechanism to implement eventual consistency, within and across bounded contexts. This promotes loose coupling by decoupling the producer (e.g., an aggregate that raises an event) from the consumers (e.g., various components that handle the event).

When bounded contexts communicate through events, you need no two-phase commits (global transactions) across them. Each transaction then performs better on its own.

## Structure

### Events have **metadata**.

Protean adds metadata such as timestamps, unique event identifiers, and version numbers to each event, so consumers can track and process events precisely.

### Events are **versioned**.

Each event carries a schema version number, so producers and consumers can manage compatibility as the event's structure changes.

### Events are **timestamped**.

Each event carries a timestamp indicating when the event occurred, which is crucial for tracking and ordering events chronologically.

### Events are identifiable uniquely.

Each event carries a structured unique identifier that indicates the origin of the event and the unique identity of the aggregate that generated the event.

### Events are written into streams.

Events are written to and read from streams. Review the section on [Streams](https://docs.proteanhq.com/dev/concepts/foundations/streams/index.md) for a detailed explanation.

## Event Types

Events are categorized into two different types based on their purpose and the kind of information they carry.

### Delta Events

Delta events capture incremental changes that have occurred in the state of an aggregate. They provide detailed information about the specific modifications made, allowing systems to apply only the necessary updates.

Delta type events record precise changes, such as attribute updates or modifications to collections within an aggregate. By focusing on incremental changes, Delta Events enable efficient updates and reduce the overhead associated with processing entire aggregates.

Delta events are a good choice when composing internal state via Event Sourcing or notifying external consumers of selected events, like `LowInventoryAlert`. They are also appropriate for composing a custom projection of the state based on events (for example in Command Query Responsibility Segregation).

#### Multiple Event Types

Aggregates usually emit events of multiple delta event types. Each event is individually associated with the aggregate.

### Fact Events

A fact event encloses the entire state of the aggregate at that specific point in time. It contains all of the attributes and values necessary to completely describe the fact in the context of your business.

A fact event is similar to a row in a database: a complete set of data pertaining to the row at that point in time.

Fact events enable a pattern known as **Event-carried State Transfer**. With these events, consumers do not have to build up the state themselves from multiple delta event types, which can be risky and error-prone, especially as data schemas evolve and change over time. Instead, they rely on the owning service to compute and produce a fully detailed fact event.

## Persistence

### Events are stored in an Event Store.

Events are often persisted in an Event Store, which acts as an append-only log of all events, ensuring a reliable history of changes.

### Events support Event Sourcing.

In Event Sourcing, the state of a domain entity is reconstructed by replaying the sequence of events from the Event Store, ensuring a complete and accurate history.

### Events are part of the transaction boundary.

Events are typically included in the transaction boundary, so they are published only if the transaction is successful.

### Events trigger side effects.

Events often lead to side effects, such as updating read models, triggering workflows, or invoking external systems. These side effects are managed by [event handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md) and [projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md).

### Events can be used to build local state in a different bounded context.

Other bounded contexts should listen to the events they are interested in and construct read-only structures within themselves. They use those structures to make decisions later. A receiver should not query the current state from the sender because the sender's state could have already mutated.

______________________________________________________________________

## Next steps

For practical details on defining and using events in Protean, see the guides:

- [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md): Defining events, event structure, metadata, versioning, and fact events.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Raising events from aggregates and entities, dispatching, and event sourcing patterns.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Consuming events and performing side effects.

For design guidance:

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Structuring events so consumers can process them reliably.
- [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): Using fact events for cross-context communication.
- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Managing event schema changes over time.
