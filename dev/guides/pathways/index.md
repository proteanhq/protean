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

| Element              | DDD | CQRS | Event Sourcing |
| -------------------- | --- | ---- | -------------- |
| Aggregates           | ✓   | ✓    | ✓              |
| Entities             | ✓   | ✓    | ✓              |
| Value Objects        | ✓   | ✓    | ✓              |
| Domain Services      | ✓   | ✓    | ✓              |
| Repositories         | ✓   | ✓    | ✓              |
| Application Services | ✓   | ✓    | ✓              |
| Commands             |     | ✓    | ✓              |
| Command Handlers     |     | ✓    | ✓              |
| Events               | ✓   | ✓    | ✓              |
| Event Handlers       | ✓   | ✓    | ✓              |
| Subscribers          | ✓   | ✓    | ✓              |
| Projections          |     | ✓    | ✓              |
| Projectors           |     | ✓    | ✓              |
| Queries              |     | ✓    | ✓              |
| Query Handlers       |     | ✓    | ✓              |
| Process Managers     |     | ✓    | ✓              |
| `@apply` decorator   |     |      | ✓              |

✓ = the pathway's reading order covers this element. An empty cell means that pathway does not cover it, and you can still add the element to a domain on that path.
