# Domain-Driven Design with Protean

When to use this path

This path suits an application that needs no commands: application services call the aggregates directly. If you are new to Protean, start with an aggregate, then commands and handlers, in the order the [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) and the [tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md) follow. The [CQRS path](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) covers commands and handlers.

## Overview

On the DDD path, you model your domain with aggregates, entities, and value objects, then use **application services** to orchestrate use cases. Repositories handle persistence, and domain events propagate side effects to event handlers.

This approach follows the patterns from Eric Evans' *Domain-Driven Design* (the "Blue Book"). There are no commands or command handlers: application services receive requests directly and coordinate the domain logic.

## Request Flow

1. The **API layer** calls a method on an Application Service
1. The Application Service loads the aggregate from a **Repository**
1. It invokes the appropriate **domain method** on the aggregate
1. The aggregate mutates its state and **raises domain events**
1. The Application Service **persists** the aggregate back through the repository
1. Domain events are dispatched to **Event Handlers** for side effects
1. The result is returned **synchronously** to the caller

## Elements You'll Use

| Element                                                                                                  | Purpose                                                              |
| -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md)                | Root entities that encapsulate business logic and enforce invariants |
| [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md)                    | Objects with identity that live within an aggregate                  |
| [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md)          | Immutable descriptive objects (Money, Address, Email)                |
| [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md)                                       | Typed attributes on domain elements                                  |
| [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) | Orchestrate use cases with `@use_case` methods                       |
| [Repositories](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md)           | Persist and retrieve aggregates                                      |
| [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md)                        | Record state changes as domain events                                |
| [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md)            | React to events with side effects                                    |
| [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)                  | Consume messages from external message brokers                       |
| [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md)        | Coordinate logic spanning multiple aggregates                        |

## Guided Reading Order

Work through these guides in order to build a complete understanding of the DDD approach:

### Define your domain model

| Step | Guide                                                                                           | What You'll Learn                                      |
| ---- | ----------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| 1    | [Set Up the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md)            | Register elements, initialize and activate your domain |
| 2    | [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md)       | Define your root entities and aggregate boundaries     |
| 3    | [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md)           | Add child objects with identity                        |
| 4    | [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) | Model immutable descriptive concepts                   |
| 5    | [Fields](https://docs.proteanhq.com/dev/reference/fields/index.md)                              | Understand the field system and data types             |
| 6    | [Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) | Connect entities with HasOne, HasMany, Reference       |

### Add business rules and behavior

With your domain model defined, you need to protect it with business rules and give it the ability to communicate what happened:

| Step | Guide                                                                                                   | What You'll Learn                  |
| ---- | ------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| 7    | [Validations & Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md)   | Enforce business rules             |
| 8    | [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md) | Change aggregate state safely      |
| 9    | [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md)         | Emit domain events from aggregates |

### Wire the application layer

With a rich domain model in place, you can orchestrate use cases and persist state:

| Step | Guide                                                                                                    | What You'll Learn                      |
| ---- | -------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| 10   | [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) | Orchestrate use cases with `@use_case` |
| 11   | [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md)     | Save aggregates through repositories   |
| 12   | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)   | Load aggregates by ID or query         |

### React to state changes

To handle side effects and coordinate across aggregates:

| Step | Guide                                                                                             | What You'll Learn                            |
| ---- | ------------------------------------------------------------------------------------------------- | -------------------------------------------- |
| 13   | [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md)     | React to domain events                       |
| 14   | [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)           | Consume messages from external brokers       |
| 15   | [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md) | Coordinate cross-aggregate logic             |
| 16   | [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md)                                 | Test your domain model and application layer |

## Relevant Patterns

These patterns complement the DDD approach:

| Pattern                                                                                                                         | What It Covers                                       |
| ------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md)                             | Keep aggregates focused and performant               |
| [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md)                         | Protect aggregate internals with controlled mutation |
| [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md) | Use rich types instead of raw strings and numbers    |
| [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md)                                     | Apply validation at the right layer                  |
| [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md)                        | Keep handlers lean, push logic into the domain model |
| [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md)         | Test domain rules without infrastructure             |
| [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md)                       | Structure your project around business concepts      |
| [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md)                         | Generate aggregate IDs before persistence            |

## When to add commands or projections

Add [commands and command handlers](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) when:

- You want explicit, auditable commands that record user intent
- You need asynchronous command processing

Add [projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) when your read and write models have diverging requirements, or when a query needs a view that the aggregate does not provide.

The application services you already have keep working beside command handlers and projections. An aggregate on this path can also be [event-sourced](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md): an application service loads and saves it with the repository's `get()` and `add()`, as for any other aggregate. Queries other than by identifier then need a projection.

See the [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) guide for a systematic decision framework.
