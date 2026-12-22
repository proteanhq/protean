# Event Sourcing

Event Sourcing is a pattern where the state of a system is derived by replaying a sequence of events, allowing complete reconstruction and auditing of past states.

# Elements

| Element             | Layer          | Purpose                                                                                                                                                                |
| ------------------- | -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Application Service | Application    | Orchestrates business operations by coordinating between the domain logic and infrastructure components.                                                               |
| Commands            | Application    | Imperative messages that request a specific action or change in the system, typically altering the state of the application or domain.                                 |
| Command Handlers    | Application    | Components responsible for executing the business logic associated with a specific command, processing the command to perform the required action or state change.     |
| Aggregates          | Domain         | A cluster of domain entities that are treated as a single unit, ensuring consistency and encapsulating business logic.                                                 |
| Events              | Domain         | A record of a significant change in state or behavior within the domain, which can trigger subsequent processing.                                                      |
| Event Handlers      | Domain         | A component that listens for specific events and executes business logic in response to those events.                                                                  |
| Projections         | Reactive       | A read model built for queries and kept up to date from domain events.                                                                                                 |
| Projectors          | Reactive       | A component that handles domain events and updates the projection it maintains.                                                                                        |
| Queries             | Reactive       | Messages that request data from a projection without changing state.                                                                                                   |
| Query Handlers      | Reactive       | Components that receive a query, read the projection and return the result.                                                                                            |
| Repository          | Application    | A data access layer that provides an abstraction for retrieving and persisting domain objects, ensuring that domain logic remains isolated from data storage concerns. |
| Event Store         | Infrastructure | A specialized storage system that captures and persists all domain events, allowing the reconstruction of aggregate states and enabling event sourcing patterns.       |

## Workflow

This workflow emphasizes the Event Sourcing pattern, where each state change is captured as an event, enabling complete traceability and the ability to reconstruct the state of the system at any point in time.

1. **Request**: A client request is made to the system, which is received by the API layer.
1. **Command**: The API layer converts the request into a Command that describes the action to perform. The API layer then passes the Command to the Command Handler.
1. **Command Handler**: The Command Handler processes the Command, interacting with the Repository to retrieve the relevant Aggregate.
1. **Hydrate**: The Repository hydrates the Aggregate by reconstructing its state from past events stored in the Event Store.
1. **Aggregate**: The Command Handler invokes the appropriate method on the Aggregate to perform the required business operation.
1. **Output**: The business method calls `raise_()` to generate an Event that describes the change. `raise_()` automatically invokes the corresponding `@apply` handler to mutate the aggregate's state, the same one that runs during event replay. Because both paths run the same handler, the live path and the replay path always produce identical results.
1. **Repository**: The generated Event is passed back to the Repository, which is responsible for persisting the Event.
1. **Event Store**: The Repository saves the Event in the Event Store, ensuring that all changes in the domain are captured as a series of events.
1. **Projector**: A Projector handles the Event and updates the Projection it maintains in the Read Store. An Event Handler can react to the same Event with side effects or a command to another Aggregate.
1. **Query Handler**: A read request arrives as a Query. The Query Handler reads the Projection and returns the result.
