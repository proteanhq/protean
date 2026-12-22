# Choose a Path

Protean supports three architectural approaches to building applications. Protean does not force a single pattern: you pick the right level of sophistication for your domain. You can change that level over time as your needs change.

Each approach **builds on the one before it**, so the concepts you learn at one level carry forward to the next:

1. **[Domain-Driven Design](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md)**: Model your domain with aggregates, application services, and repositories. Events propagate side effects.
1. **[CQRS](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md)**: Separate reads from writes with explicit commands, command handlers, and read-optimized projections. Builds on everything in DDD.
1. **[Event Sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md)**: Derive state from event replay instead of storing snapshots. Adds full audit trails and temporal queries. Builds on everything in CQRS.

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

This matrix shows which Protean domain elements are used in each architectural approach:

| Element              | DDD | CQRS | Event Sourcing |
| -------------------- | --- | ---- | -------------- |
| Aggregates           | ✓   | ✓    | ✓              |
| Entities             | ✓   | ✓    | ✓              |
| Value Objects        | ✓   | ✓    | ✓              |
| Domain Services      | ✓   | ✓    | ✓              |
| Repositories         | ✓   | ✓    | ✓              |
| Application Services | ✓   |      |                |
| Commands             |     | ✓    | ✓              |
| Command Handlers     |     | ✓    | ✓              |
| Events               | ✓   | ✓    | ✓              |
| Event Handlers       | ✓   | ✓    | ✓              |
| Subscribers          | ✓   | ✓    | ✓              |
| Projections          |     | ✓    | ✓              |
| Projectors           |     | ✓    | ✓              |
| `@apply` decorator   |     |      | ✓              |

✓ = core to this path. An empty cell means the path does not use the element.
