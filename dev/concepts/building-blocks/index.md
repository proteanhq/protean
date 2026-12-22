# Building Blocks

Building blocks are the tactical patterns of Domain-Driven Design: the concrete elements you use to model, enforce, and evolve business logic in code. Protean provides a base class for each pattern, declared with a class statement, so you can focus on domain semantics rather than infrastructure code.

The elements are organized into four layers, each with a distinct responsibility.

## Domain Model

The domain model holds the business logic of the system. It captures the essential complexity of the business in code: the concepts, rules, and relationships that the software exists to serve.

| Element                                                                                            | Purpose                                                            |
| -------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| [Aggregate](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md)           | Root entity and transaction boundary for a cluster of objects      |
| [Entity](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md)                | Object with unique identity, always accessed through its aggregate |
| [Value Object](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md)     | Immutable, identity-less object defined entirely by its attributes |
| [Domain Service](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md) | Stateless operation that spans multiple aggregates                 |

## Application Layer

The application layer receives requests from the external world and passes them to the domain model. It translates intentions into domain operations without containing business logic itself.

| Element                                                                                                      | Purpose                                                                     |
| ------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------- |
| [Application Service](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md) | Coordinates a use-case by orchestrating aggregates and domain services      |
| [Command](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md)                         | Immutable DTO expressing an intent to change state                          |
| [Command Handler](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md)         | Receives a command, loads the aggregate, invokes domain logic, and persists |

## Reactive Layer

The reactive layer responds to things that have already happened. Reactive elements propagate state changes, maintain read models, and connect to external systems. None of this work couples back to the code that produced the original change.

| Element                                                                                              | Purpose                                                                    |
| ---------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| [Event](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md)                     | Immutable fact recording a state change in the domain                      |
| [Event Handler](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md)     | Reacts to domain events with side effects and cross-aggregate coordination |
| [Process Manager](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md) | Stateful coordinator for multi-step processes spanning multiple aggregates |
| [Projection](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md)           | Read-optimized, denormalized view of domain data                           |
| [Projector](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md)             | Specialized handler that keeps a projection in sync with domain events     |
| [Query](https://docs.proteanhq.com/dev/concepts/building-blocks/queries/index.md)                    | Immutable, validated read intent targeting a projection                    |
| [Query Handler](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md)     | Processes named read intents and returns results from projections          |
| [Subscriber](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md)           | Consumes messages from an external message broker                          |

## Persistence

Persistence elements separate the domain model from storage technology, so aggregates do not depend on how and where they are stored.

| Element                                                                                     | Purpose                                                          |
| ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| [Repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md) | Collection-oriented interface to persist and retrieve aggregates |
