# CQRS with Protean

Builds on the domain model

This path adds commands, command handlers and projections to the aggregates, entities and value objects of the [DDD path](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md). The [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) and the [tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md) follow this path: they start with an aggregate, then add commands and handlers.

## Overview

CQRS (Command Query Responsibility Segregation) separates your application into a **write side** and a **read side**. On the write side, explicit Commands capture user intent and Command Handlers orchestrate aggregate changes. On the read side, Projections provide query-optimized views built from domain events.

This replaces Application Services with a more structured pattern: instead of calling methods directly, the API layer submits Commands via `domain.process()`, and Command Handlers execute the business logic. Events flow to Projectors that maintain read models optimized for each query need.

## Request Flow

1. The **API layer** creates a Command and submits it via `domain.process()`
1. The framework **dispatches** the command to the appropriate Command Handler
1. The handler loads the aggregate from the **Repository**
1. It invokes the **domain method** on the aggregate
1. The aggregate mutates state and **raises events**
1. The handler **persists** the aggregate
1. Events flow to **Event Handlers** for side effects and to **Projectors** that update read-optimized **Projections**

## What CQRS Adds to DDD

| DDD Element             | CQRS Replacement/Addition                                       |
| ----------------------- | --------------------------------------------------------------- |
| Application Services    | **Commands** + **Command Handlers** replace direct method calls |
| —                       | **Projections** provide dedicated read models                   |
| —                       | **Projectors** build projections from events                    |
| Events + Event Handlers | Same as DDD, but now also feed projectors                       |
| Repositories            | Same as DDD                                                     |

## Elements You'll Use

Everything from the [DDD pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md), **plus**:

| Element                                                                                          | Purpose                                               |
| ------------------------------------------------------------------------------------------------ | ----------------------------------------------------- |
| [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md)                 | Immutable DTOs representing intent to change state    |
| [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md) | Process commands and orchestrate aggregate changes    |
| [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)          | Read-optimized views stored in database or cache      |
| [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)    | Process named read intents and return projection data |
| [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)          | Consume messages from external message brokers        |
| [Server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md)                      | Async processing engine for events and commands       |

## Guided Reading Order

If you've already worked through the DDD pathway, pick up from step 4. Otherwise, start from the beginning:

### Start with the domain model

| Step | Guide                                                                                      | What You'll Learn                                      |
| ---- | ------------------------------------------------------------------------------------------ | ------------------------------------------------------ |
| 1    | [Set Up the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md)       | Register elements, initialize and activate your domain |
| 2    | [Define Domain Elements](https://docs.proteanhq.com/dev/guides/domain-definition/index.md) | Aggregates, entities, value objects, fields            |
| 3    | [Add Rules and Behavior](https://docs.proteanhq.com/dev/guides/domain-behavior/index.md)   | Validations, invariants, mutations, raising events     |

### Add the command side

With the domain model in place, replace direct method calls with explicit commands that capture user intent:

| Step | Guide                                                                                                | What You'll Learn                          |
| ---- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| 4    | [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md)                     | Define commands that capture user intent   |
| 5    | [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md)     | Process commands and coordinate aggregates |
| 6    | [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md) | Save and load aggregates via repositories  |

### Build the read side

With commands flowing through the write path, you can define events and build query-optimized read models:

| Step | Guide                                                                                         | What You'll Learn                                         |
| ---- | --------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| 7    | [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md)             | Define domain events                                      |
| 8    | [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) | React to events for side effects and cross-aggregate sync |
| 9    | [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)       | Build read-optimized views from events                    |

### React and coordinate

To manage multi-step workflows, run asynchronous processing, and configure infrastructure:

| Step | Guide                                                                                             | What You'll Learn                                 |
| ---- | ------------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| 10   | [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md) | Coordinate multi-step processes across aggregates |
| 11   | [Server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md)                       | Run the async processing engine                   |
| 12   | [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md)                  | Configure databases, brokers, and event stores    |
| 13   | [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md)                                 | Test commands, handlers, and projections          |

## Relevant Patterns

These patterns complement the CQRS approach. The first group applies to any DDD project; the second group addresses concerns specific to CQRS:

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
| [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md)                                     | Ensure commands can be safely retried                |
| [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md)                     | Shape events around downstream needs                 |
| [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md)                         | Handle duplicate events gracefully                   |
| [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md)     | Manage multi-step workflows with process managers    |

## When to Evolve to Event Sourcing

Consider moving to [Event Sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) when an aggregate meets **two or more** of these criteria:

- **Strong auditability required**: Regulatory compliance or financial transactions requiring complete traceability
- **Temporal analysis needed**: Historical reporting or state reconstruction at any point in time
- **Complex state transitions**: Multi-step workflows with intricate business rules
- **Event-driven integration**: Other bounded contexts consume your events as their primary data source

Note

You don't have to move your entire domain to Event Sourcing. Protean supports mixing CQRS and Event Sourcing **at the aggregate level** within the same domain. See the [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) guide for the full decision framework.
