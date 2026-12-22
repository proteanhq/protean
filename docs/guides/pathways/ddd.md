# Domain-Driven Design with Protean

!!! info "When to use this path"
    This path suits an application that needs no commands: application
    services call the aggregates directly. If you are new to Protean, start
    with an aggregate, then commands and handlers, in the order the
    [quickstart](../getting-started/quickstart.md) and the
    [tutorial](../getting-started/tutorial/index.md) follow. The
    [CQRS path](./cqrs.md) covers commands and handlers.

## Overview

On the DDD path, you model your domain with aggregates, entities,
and value objects, then use **application services** to orchestrate use cases.
Repositories handle persistence, and domain events propagate side effects
to event handlers.

This approach follows the patterns from Eric Evans' *Domain-Driven Design*
(the "Blue Book"). There are no commands or command handlers: application
services receive requests directly and coordinate the domain logic.

## Request Flow

```mermaid
sequenceDiagram
    autonumber
    participant API as API Layer
    participant AS as Application Service
    participant R as Repository
    participant Agg as Aggregate
    participant EH as Event Handler

    API->>AS: Call use case method
    AS->>R: Load aggregate
    R-->>AS: Aggregate
    AS->>Agg: Invoke domain method
    Agg->>Agg: Mutate state, raise event
    AS->>R: Persist aggregate
    R-->>EH: Domain event dispatched
    EH->>EH: Handle side effects
    AS-->>API: Return result
```

1. The **API layer** calls a method on an Application Service
2. The Application Service loads the aggregate from a **Repository**
3. It invokes the appropriate **domain method** on the aggregate
4. The aggregate mutates its state and **raises domain events**
5. The Application Service **persists** the aggregate back through the
   repository
6. Domain events are dispatched to **Event Handlers** for side effects
7. The result is returned **synchronously** to the caller

## Elements You'll Use

| Element | Purpose |
|---------|---------|
| [Aggregates](../domain-definition/aggregates.md) | Root entities that encapsulate business logic and enforce invariants |
| [Entities](../domain-definition/entities.md) | Objects with identity that live within an aggregate |
| [Value Objects](../domain-definition/value-objects.md) | Immutable descriptive objects (Money, Address, Email) |
| [Fields](../../reference/fields/index.md) | Typed attributes on domain elements |
| [Application Services](../change-state/application-services.md) | Orchestrate use cases with `@use_case` methods |
| [Repositories](../change-state/persist-aggregates.md) | Persist and retrieve aggregates |
| [Events](../domain-definition/events.md) | Record state changes as domain events |
| [Event Handlers](../consume-state/event-handlers.md) | React to events with side effects |
| [Subscribers](../consume-state/subscribers.md) | Consume messages from external message brokers |
| [Domain Services](../domain-behavior/domain-services.md) | Coordinate logic spanning multiple aggregates |

## Guided Reading Order

Work through these guides in order to build a complete understanding of the
DDD approach:

### Define your domain model

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 1 | [Set Up the Domain](../compose-a-domain/index.md) | Register elements, initialize and activate your domain |
| 2 | [Aggregates](../domain-definition/aggregates.md) | Define your root entities and aggregate boundaries |
| 3 | [Entities](../domain-definition/entities.md) | Add child objects with identity |
| 4 | [Value Objects](../domain-definition/value-objects.md) | Model immutable descriptive concepts |
| 5 | [Fields](../../reference/fields/index.md) | Understand the field system and data types |
| 6 | [Relationships](../domain-definition/relationships.md) | Connect entities with HasOne, HasMany, Reference |

### Add business rules and behavior

With your domain model defined, you need to protect it with business rules
and give it the ability to communicate what happened:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 7 | [Validations & Invariants](../domain-behavior/invariants.md) | Enforce business rules |
| 8 | [Aggregate Mutation](../domain-behavior/aggregate-mutation.md) | Change aggregate state safely |
| 9 | [Raising Events](../domain-behavior/raising-events.md) | Emit domain events from aggregates |

### Wire the application layer

With a rich domain model in place, you can orchestrate use cases and persist
state:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 10 | [Application Services](../change-state/application-services.md) | Orchestrate use cases with `@use_case` |
| 11 | [Persist Aggregates](../change-state/persist-aggregates.md) | Save aggregates through repositories |
| 12 | [Retrieve Aggregates](../change-state/retrieve-aggregates.md) | Load aggregates by ID or query |

### React to state changes

To handle side effects and coordinate across aggregates:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 13 | [Event Handlers](../consume-state/event-handlers.md) | React to domain events |
| 14 | [Subscribers](../consume-state/subscribers.md) | Consume messages from external brokers |
| 15 | [Domain Services](../domain-behavior/domain-services.md) | Coordinate cross-aggregate logic |
| 16 | [Testing](../testing/index.md) | Test your domain model and application layer |

## Relevant Patterns

These patterns complement the DDD approach:

| Pattern | What It Covers |
|---------|---------------|
| [Design Small Aggregates](../../patterns/design-small-aggregates.md) | Keep aggregates focused and performant |
| [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md) | Protect aggregate internals with controlled mutation |
| [Replace Primitives with Value Objects](../../patterns/replace-primitives-with-value-objects.md) | Use rich types instead of raw strings and numbers |
| [Validation Layering](../../patterns/validation-layering.md) | Apply validation at the right layer |
| [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md) | Keep handlers lean, push logic into the domain model |
| [Testing Domain Logic in Isolation](../../patterns/testing-domain-logic-in-isolation.md) | Test domain rules without infrastructure |
| [Organize by Domain Concept](../../patterns/organize-by-domain-concept.md) | Structure your project around business concepts |
| [Creating Identities Early](../../patterns/creating-identities-early.md) | Generate aggregate IDs before persistence |

## When to add commands or projections

Add [commands and command handlers](./cqrs.md) when:

- You want explicit, auditable commands that record user intent
- You need asynchronous command processing

Add [projections](../consume-state/projections.md) when your read and write
models have diverging requirements, or when a query needs a view that the
aggregate does not provide.

The application services you already have keep working beside command
handlers and projections. An aggregate on this path can also be
[event-sourced](./event-sourcing.md): an application service loads and saves
it with the repository's `get()` and `add()`, as for any other aggregate.
Queries other than by identifier then need a projection.

See the [Architecture Decision](../../concepts/architecture/architecture-decision.md)
guide for a systematic decision framework.
