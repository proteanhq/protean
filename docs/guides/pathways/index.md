# Choose a Path

Protean supports three architectural approaches to building applications.
Every approach uses the same building blocks: aggregates, entities, value
objects and domain events. The approaches differ in three choices:

- How a request reaches an aggregate: through an application service, or as a
  command that a command handler processes.
- Where reads come from: the aggregates through their repositories, or
  projections built from events.
- How each aggregate stores its state: as its current state, or as the events
  that produced it.

You can combine the choices in one domain. Application services and command
handlers can run side by side, and each aggregate chooses its own storage.

- **[Domain-Driven Design](./ddd.md)**: Application services call the
  aggregates directly. Events propagate side effects.
- **[CQRS](./cqrs.md)**: Commands carry requests to command handlers, and
  projections serve reads from a model built for them.
- **[Event Sourcing](./event-sourcing.md)**: An aggregate derives its state
  by replaying its events, which gives a full audit trail and temporal
  queries. An event-sourced aggregate loads only by its identifier, so
  queries that filter or list aggregates go through a projection.

!!! tip "New to Protean"
    Start with an aggregate, then add commands and command handlers. The
    [quickstart](../getting-started/quickstart.md) and the
    [tutorial](../getting-started/tutorial/index.md) follow that order. Add
    projections when reads need their own model. The DDD path calls the
    aggregate from application services and suits an application that needs no
    commands. The [Architecture
    Decision](../../concepts/architecture/architecture-decision.md) page helps
    you choose a path for each aggregate.

## What a pathway gives you

Each pathway page gives you:

- A brief overview of the architectural approach
- A diagram of the request flow
- The specific Protean elements you'll use
- A **guided reading order** through the existing documentation

The pathway pages are not standalone tutorials. They give you an overview of
the approach and then link you to the detailed guides for each concept. Each
pathway page is a curated reading list for the architecture you choose.

## What Elements Do I Need?

| Element              | DDD | CQRS | Event Sourcing |
|----------------------|:---:|:----:|:--------------:|
| [Aggregates](../../concepts/building-blocks/aggregates.md) |  ✓  |  ✓   |  ✓             |
| [Entities](../../concepts/building-blocks/entities.md) |  ✓  |  ✓   |  ✓             |
| [Value Objects](../../concepts/building-blocks/value-objects.md) |  ✓  |  ✓   |  ✓             |
| [Domain Services](../../concepts/building-blocks/domain-services.md) |  ✓  |  ✓   |  ✓             |
| [Repositories](../../concepts/building-blocks/repositories.md) |  ✓  |  ✓   |  ✓             |
| [Application Services](../../concepts/building-blocks/application-services.md) |  ✓  |  ✓   |  ✓             |
| [Commands](../../concepts/building-blocks/commands.md) |     |  ✓   |  ✓             |
| [Command Handlers](../../concepts/building-blocks/command-handlers.md) |     |  ✓   |  ✓             |
| [Events](../../concepts/building-blocks/events.md) |  ✓  |  ✓   |  ✓             |
| [Event Handlers](../../concepts/building-blocks/event-handlers.md) |  ✓  |  ✓   |  ✓             |
| [Subscribers](../../concepts/building-blocks/subscribers.md) |  ✓  |  ✓   |  ✓             |
| [Projections](../../concepts/building-blocks/projections.md) |     |  ✓   |  ✓             |
| [Projectors](../../concepts/building-blocks/projectors.md) |     |  ✓   |  ✓             |
| [Queries](../../concepts/building-blocks/queries.md) |     |  ✓   |  ✓             |
| [Query Handlers](../../concepts/building-blocks/query-handlers.md) |     |  ✓   |  ✓             |
| [Process Managers](../../concepts/building-blocks/process-managers.md) |     |  ✓   |  ✓             |
| `@apply` decorator   |     |      |  ✓             |

✓ = the pathway's reading order covers this element. An empty cell means that pathway does not cover it, and you can still add the element to a domain on that path.

## Relevant patterns

| Pattern | What It Covers | DDD | CQRS | Event Sourcing |
|---------|---------------|:---:|:----:|:--------------:|
| [Design Small Aggregates](../../patterns/design-small-aggregates.md) | Keep aggregates focused and performant | ✓ | ✓ | ✓ |
| [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md) | Protect aggregate internals with controlled mutation | ✓ | ✓ | ✓ |
| [Replace Primitives with Value Objects](../../patterns/replace-primitives-with-value-objects.md) | Use rich types instead of raw strings and numbers | ✓ | ✓ | ✓ |
| [Validation Layering](../../patterns/validation-layering.md) | Apply validation at the right layer | ✓ | ✓ | ✓ |
| [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md) | Keep handlers lean, push logic into the domain model | ✓ | ✓ | ✓ |
| [Testing Domain Logic in Isolation](../../patterns/testing-domain-logic-in-isolation.md) | Test domain rules without infrastructure | ✓ | ✓ | ✓ |
| [Organize by Domain Concept](../../patterns/organize-by-domain-concept.md) | Structure your project around business concepts | ✓ | ✓ | ✓ |
| [Creating Identities Early](../../patterns/creating-identities-early.md) | Generate aggregate IDs before persistence | ✓ | ✓ | ✓ |
| [Command Idempotency](../../patterns/command-idempotency.md) | Ensure commands can be safely retried | | ✓ | ✓ |
| [Design Events for Consumers](../../patterns/design-events-for-consumers.md) | Shape events around downstream needs | | ✓ | ✓ |
| [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md) | Handle duplicate events gracefully | | ✓ | ✓ |
| [Coordinating Long-Running Processes](../../patterns/coordinating-long-running-processes.md) | Manage multi-step workflows with process managers | | ✓ | ✓ |
| [Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md) | Evolve event schemas over time | | | ✓ |

✓ = the pattern addresses a concern of that pathway.
