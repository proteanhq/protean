# Choose a Path

Protean supports three architectural approaches to building applications. Every approach uses the same building blocks: aggregates, entities, value objects and domain events. The approaches differ in three choices:

- How a request reaches an aggregate: through an application service, or as a command that a command handler processes.
- Where reads come from: the aggregates through their repositories, or projections built from events.
- How each aggregate stores its state: as its current state, or as the events that produced it.

You can combine the choices in one domain. Application services and command handlers can run side by side, and each aggregate chooses its own storage.

- **[Domain-Driven Design](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md)**: Application services call the aggregates directly. Events propagate side effects.
- **[CQRS](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md)**: Commands carry requests to command handlers, and projections serve reads from a model built for them.
- **[Event Sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md)**: An aggregate derives its state by replaying its events, which gives a full audit trail and temporal queries. An event-sourced aggregate loads only by its identifier, so queries that filter or list aggregates go through a projection.

New to Protean

Start with an aggregate, then add commands and command handlers. The [quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md) and the [tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md) follow that order. Add projections when reads need their own model. The DDD path calls the aggregate from application services and suits an application that needs no commands. The [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) page helps you choose a path for each aggregate.

## What a pathway gives you

Each pathway page gives you:

- A brief overview of the architectural approach
- A diagram of the request flow
- The specific Protean elements you'll use
- A **guided reading order** through the existing documentation

The pathway pages are not standalone tutorials. They give you an overview of the approach and then link you to the detailed guides for each concept. Each pathway page is a curated reading list for the architecture you choose.

## What Elements Do I Need?

| Element                                                                                                       | DDD | CQRS | Event Sourcing |
| ------------------------------------------------------------------------------------------------------------- | --- | ---- | -------------- |
| [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md)                     | ✓   | ✓    | ✓              |
| [Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md)                         | ✓   | ✓    | ✓              |
| [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md)               | ✓   | ✓    | ✓              |
| [Domain Services](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md)           | ✓   | ✓    | ✓              |
| [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md)                 | ✓   | ✓    | ✓              |
| [Application Services](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md) | ✓   | ✓    | ✓              |
| [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md)                         |     | ✓    | ✓              |
| [Command Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md)         |     | ✓    | ✓              |
| [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md)                             | ✓   | ✓    | ✓              |
| [Event Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md)             | ✓   | ✓    | ✓              |
| [Subscribers](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md)                   | ✓   | ✓    | ✓              |
| [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md)                   |     | ✓    | ✓              |
| [Projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md)                     |     | ✓    | ✓              |
| [Queries](https://docs.proteanhq.com/dev/concepts/building-blocks/queries/index.md)                           |     | ✓    | ✓              |
| [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md)             |     | ✓    | ✓              |
| [Process Managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md)         |     | ✓    | ✓              |
| `@apply` decorator                                                                                            |     |      | ✓              |

✓ = the pathway's reading order covers this element. An empty cell means that pathway does not cover it, and you can still add the element to a domain on that path.

## Relevant patterns

| Pattern                                                                                                                         | What It Covers                                       | DDD | CQRS | Event Sourcing |
| ------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- | --- | ---- | -------------- |
| [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md)                             | Keep aggregates focused and performant               | ✓   | ✓    | ✓              |
| [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md)                         | Protect aggregate internals with controlled mutation | ✓   | ✓    | ✓              |
| [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md) | Use rich types instead of raw strings and numbers    | ✓   | ✓    | ✓              |
| [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md)                                     | Apply validation at the right layer                  | ✓   | ✓    | ✓              |
| [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md)                        | Keep handlers lean, push logic into the domain model | ✓   | ✓    | ✓              |
| [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md)         | Test domain rules without infrastructure             | ✓   | ✓    | ✓              |
| [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md)                       | Structure your project around business concepts      | ✓   | ✓    | ✓              |
| [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md)                         | Generate aggregate IDs before persistence            | ✓   | ✓    | ✓              |
| [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md)                                     | Ensure commands can be safely retried                |     | ✓    | ✓              |
| [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md)                     | Shape events around downstream needs                 |     | ✓    | ✓              |
| [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md)                         | Handle duplicate events gracefully                   |     | ✓    | ✓              |
| [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md)     | Manage multi-step workflows with process managers    |     | ✓    | ✓              |
| [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md)               | Evolve event schemas over time                       |     |      | ✓              |

✓ = the pattern addresses a concern of that pathway.
