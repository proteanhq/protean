# Event Sourcing with Protean

Uses projections for reads

Event Sourcing changes how an aggregate stores its state. An event-sourced aggregate loads only by its identifier, so queries that filter or list aggregates go through a projection, which the [CQRS pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) covers. Requests reach the aggregate through commands or application services, as on the other paths.

Hands-On Tutorial

For a practical, project-based introduction, see the **[Event Sourcing Tutorial](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/index.md)**: a 22-chapter guide that builds a complete banking platform from scratch and covers every Event Sourcing capability in Protean.

## Overview

In Event Sourcing, aggregate state is not stored as a snapshot in a database. Instead, every state change is captured as an **event**, and the aggregate's current state is **reconstructed by replaying** its event history. This gives you a complete, immutable audit trail and the ability to answer "what was the state at time T?" for any aggregate.

In Protean, you enable Event Sourcing on a per-aggregate basis by marking it with `event_sourced=True`. The aggregate uses `@apply` methods to define how each event type mutates state, and an Event Sourced Repository handles persistence to the event store.

## Request Flow

1. The **API layer** submits a Command via `domain.process()`
1. The Command Handler asks the **Event Sourced Repository** to load the aggregate
1. The repository **fetches all events** for that aggregate from the Event Store
1. It **replays** them through the aggregate's `@apply` methods to rebuild current state
1. The handler invokes the **domain method**, which calls `raise_()`, `raise_()` automatically invokes the corresponding `@apply` handler, mutating state in-place
1. The repository **appends** the new events to the Event Store
1. Events flow to **Projectors** that update read-optimized **Projections**

## What changes for an event-sourced aggregate

| Element                                                         | Change for an event-sourced aggregate                                                                          |
| --------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `class X(Aggregate):`                                           | Add `event_sourced=True` class keyword                                                                         |
| Aggregate methods                                               | Use `@apply` decorator for event application                                                                   |
| `class X(Repository, part_of=Y):`                               | Replace with a subclass of `EventSourcedRepository`, with `part_of=<Aggregate>` as a class keyword             |
| Persistence Store                                               | Replace with **Event Store** (e.g., Message DB)                                                                |
| Application Services, Command Handlers, Projections, Projectors | Keep their code when they load the aggregate by identifier and change its state only through aggregate methods |

## Elements You'll Use

Every element of the [CQRS pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md) works with an event-sourced aggregate. These elements are specific to event sourcing:

| Element                  | Purpose                                                                                                               |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| Event Sourced Aggregates | Aggregates with `event_sourced=True` that derive state from events                                                    |
| `@apply` decorator       | Methods that define how each event type mutates aggregate state, called automatically by `raise_()` and during replay |
| Event Sourced Repository | Persists events and reconstructs aggregates from event streams                                                        |

An event-sourced aggregate stores its events through an [Event Store adapter](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md), such as Message DB. The event store also carries commands and events on every path, and fact events, which capture the full aggregate state after each change, are available on state-stored aggregates too.

## Guided Reading Order

Read steps 1 to 3 of the [CQRS pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md), which cover the domain model, first if you have not. Steps 4 and 5 there cover commands and command handlers, if requests reach your aggregates that way. Then read these guides:

### Understand the foundations

| Step | Guide                                                                                                   | What You'll Learn                                      |
| ---- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| 1    | [Event Sourcing Concepts](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) | Theory and workflow of event sourcing                  |
| 2    | [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md)                       | Delta events vs. fact events                           |
| 3    | [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md)         | How aggregates raise events and the `@apply` decorator |

### Persist and organize events

With the event model understood, learn how events are stored, streamed, and replayed:

| Step | Guide                                                                                                    | What You'll Learn                     |
| ---- | -------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| 4    | [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md)     | Event sourced repositories            |
| 5    | [Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) | How events are organized into streams |

### Build read models and process events

Events are your single source of truth. Use them to power read-optimized views and asynchronous processing:

| Step | Guide                                                                                         | What You'll Learn                          |
| ---- | --------------------------------------------------------------------------------------------- | ------------------------------------------ |
| 6    | [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)       | Build read models from event streams       |
| 7    | [Server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md)                   | Process events asynchronously              |
| 8    | [Event Store adapters](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) | Configure Message DB or other event stores |

### Coordinate, evolve, and test

To manage cross-aggregate workflows, evolve event schemas over time, and verify everything works:

| Step | Guide                                                                                                        | What You'll Learn                                 |
| ---- | ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------- |
| 9    | [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md)            | Coordinate multi-step processes across aggregates |
| 10   | [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) | When to event-source an aggregate                 |
| 11   | [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md)              | Transform old event schemas during replay         |
| 12   | [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md)                                            | Test event-sourced aggregates and projections     |

## Relevant Patterns

These patterns complement the Event Sourcing approach. They span aggregate design, command and event handling, and event schema evolution:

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
| [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md)               | Evolve event schemas over time                       |

## Key Concepts

### The `@apply` Decorator

In event-sourced aggregates, state changes are expressed through events. The `@apply` decorator marks methods that define how each event type mutates the aggregate's state. Protean invokes these `@apply` methods automatically from `raise_()` during live operations and during event replay, so they are the **single source of truth** for all state mutations:

```
from protean import Aggregate, Domain, Event, apply
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    total: Float(required=True)


class OrderCancelled(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    status: String(default="draft")
    total: Float(default=0.0)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, total=self.total))

    @apply
    def placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.status = "placed"
        self.total = event.total

    @apply
    def cancelled(self, event: OrderCancelled):
        self.status = "cancelled"
```

When `place()` calls `raise_()`, the framework automatically invokes `placed()` to apply the state change. The same `placed()` method runs during replay when the aggregate is loaded from the event store. Replay starts from a blank aggregate, so `placed()` also sets `id` from the event. Every event raised by an ES aggregate **must** have a corresponding `@apply` handler. If one is missing, `raise_()` raises `IncorrectUsageError`.

### Fact Events

When `fact_events=True` is set on an aggregate, Protean auto-generates a snapshot event after every state change. This captures the complete current state of the aggregate, making it easy for downstream consumers to build projections without replaying the full event history.

### Mixing Patterns Per Aggregate

Each aggregate in a domain chooses its own storage. Some aggregates can use standard repositories while others use event sourcing. The decision is explicit and per-aggregate:

```
from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Product(Aggregate): ...


class Order(Aggregate, event_sourced=True): ...
```

See the [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) guide for criteria on choosing the right pattern per aggregate.
