# Event Sourcing with Protean

!!! info "Uses projections for reads"
    Event Sourcing changes how an aggregate stores its state. An
    event-sourced aggregate loads only by its identifier, so queries that
    filter or list aggregates go through a projection, which the [CQRS
    pathway](./cqrs.md) covers.
    Requests reach the aggregate through commands or application services, as
    on the other paths.

!!! tip "Hands-On Tutorial"
    For a practical, project-based introduction, see the
    **[Event Sourcing Tutorial](../getting-started/es-tutorial/index.md)**: a
    22-chapter guide that builds a complete banking platform from
    scratch and covers every Event Sourcing capability in Protean.

## Overview

In Event Sourcing, aggregate state is not stored as a snapshot in a
database. Instead, every state change is captured as an **event**, and the
aggregate's current state is **reconstructed by replaying** its event
history. This gives you a complete, immutable audit trail and the ability
to answer "what was the state at time T?" for any aggregate.

In Protean, you enable Event Sourcing on a per-aggregate basis by marking
it with `event_sourced=True`. The aggregate uses `@apply` methods to
define how each event type mutates state, and an Event Sourced Repository
handles persistence to the event store.

## Request Flow

```mermaid
sequenceDiagram
    autonumber
    participant API as API Layer
    participant D as domain.process()
    participant CH as Command Handler
    participant ESR as ES Repository
    participant ES as Event Store
    participant Agg as Aggregate
    participant P as Projector
    participant Proj as Projection

    API->>D: Submit Command
    D->>CH: Dispatch to handler
    CH->>ESR: Load aggregate
    ESR->>ES: Fetch events for stream
    ES-->>ESR: Event history
    ESR->>Agg: Replay events to rebuild state
    CH->>Agg: Invoke domain method
    Agg->>Agg: Raise new event(s)
    CH->>ESR: Persist aggregate
    ESR->>ES: Append new events
    ES-->>P: Events dispatched
    P->>Proj: Update read model
```

1. The **API layer** submits a Command via `domain.process()`
2. The Command Handler asks the **Event Sourced Repository** to load the
   aggregate
3. The repository **fetches all events** for that aggregate from the Event
   Store
4. It **replays** them through the aggregate's `@apply` methods to rebuild
   current state
5. The handler invokes the **domain method**, which calls `raise_()`, `raise_()`
   automatically invokes the corresponding `@apply` handler, mutating state in-place
6. The repository **appends** the new events to the Event Store
7. Events flow to **Projectors** that update read-optimized **Projections**

## What changes for an event-sourced aggregate

| Element | Change for an event-sourced aggregate |
|---------|---------------------------------------|
| `class X(Aggregate):` | Add `event_sourced=True` class keyword |
| Aggregate methods | Use `@apply` decorator for event application |
| `class X(Repository, part_of=Y):` | Replace with a subclass of `EventSourcedRepository`, with `part_of=<Aggregate>` as a class keyword |
| Persistence Store | Replace with **Event Store** (e.g., Message DB) |
| Application Services, Command Handlers, Projections, Projectors | Keep their code when they load the aggregate by identifier and change its state only through aggregate methods |

## Elements You'll Use

Every element of the [CQRS pathway](./cqrs.md) works with an event-sourced
aggregate. These elements are specific to event sourcing:

| Element | Purpose |
|---------|---------|
| Event Sourced Aggregates | Aggregates with `event_sourced=True` that derive state from events |
| `@apply` decorator | Methods that define how each event type mutates aggregate state, called automatically by `raise_()` and during replay |
| Event Sourced Repository | Persists events and reconstructs aggregates from event streams |

An event-sourced aggregate stores its events through an [Event Store
adapter](../../reference/adapters/eventstore/index.md), such as Message DB.
The event store also carries commands and events on every path, and fact
events, which capture the full aggregate state after each change, are
available on state-stored aggregates too.

## Guided Reading Order

Read steps 1 to 3 of the [CQRS pathway](./cqrs.md), which cover the domain
model, first if you have not. Steps 4 and 5 there cover commands and command
handlers, if requests reach your aggregates that way. Then read these guides:

### Understand the foundations

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 1 | [Event Sourcing Concepts](../../concepts/architecture/event-sourcing.md) | Theory and workflow of event sourcing |
| 2 | [Events](../domain-definition/events.md) | Delta events vs. fact events |
| 3 | [Raising Events](../domain-behavior/raising-events.md) | How aggregates raise events and the `@apply` decorator |

### Persist and organize events

With the event model understood, learn how events are stored, streamed, and
replayed:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 4 | [Persist Aggregates](../change-state/persist-aggregates.md) | Event sourced repositories |
| 5 | [Stream Categories](../../concepts/async-processing/stream-categories.md) | How events are organized into streams |

### Build read models and process events

Events are your single source of truth. Use them to power read-optimized
views and asynchronous processing:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 6 | [Projections](../consume-state/projections.md) | Build read models from event streams |
| 7 | [Server](../../concepts/async-processing/index.md) | Process events asynchronously |
| 8 | [Event Store adapters](../../reference/adapters/eventstore/index.md) | Configure Message DB or other event stores |

### Coordinate, evolve, and test

To manage cross-aggregate workflows, evolve event schemas over time, and
verify everything works:

| Step | Guide | What You'll Learn |
|------|-------|-------------------|
| 9 | [Process Managers](../consume-state/process-managers.md) | Coordinate multi-step processes across aggregates |
| 10 | [Architecture Decision](../../concepts/architecture/architecture-decision.md) | When to event-source an aggregate |
| 11 | [Event Upcasting](../consume-state/event-upcasting.md) | Transform old event schemas during replay |
| 12 | [Testing](../testing/index.md) | Test event-sourced aggregates and projections |

## Relevant Patterns

These patterns complement the Event Sourcing approach. They span aggregate
design, command and event handling, and event schema evolution:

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
| [Command Idempotency](../../patterns/command-idempotency.md) | Ensure commands can be safely retried |
| [Design Events for Consumers](../../patterns/design-events-for-consumers.md) | Shape events around downstream needs |
| [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md) | Handle duplicate events gracefully |
| [Coordinating Long-Running Processes](../../patterns/coordinating-long-running-processes.md) | Manage multi-step workflows with process managers |
| [Event Versioning and Evolution](../../patterns/event-versioning-and-evolution.md) | Evolve event schemas over time |

## Key Concepts

### The `@apply` Decorator

In event-sourced aggregates, state changes are expressed through events.
The `@apply` decorator marks methods that define how each event type
mutates the aggregate's state. Protean invokes these `@apply` methods
automatically from `raise_()` during live operations and during event replay,
so they are the **single source of truth** for all state mutations:

```python
--8<-- "guides/pathways/event-sourcing/001/domain.py:aggregate"
```

When `place()` calls `raise_()`, the framework automatically invokes
`placed()` to apply the state change. The same `placed()` method runs
during replay when the aggregate is loaded from the event store. Replay
starts from a blank aggregate, so `placed()` also sets `id` from the event.
Every event raised by an ES aggregate **must** have a corresponding `@apply`
handler. If one is missing, `raise_()` raises `IncorrectUsageError`.

### Fact Events

When `fact_events=True` is set on an aggregate, Protean auto-generates a
snapshot event after every state change. This captures the complete current
state of the aggregate, making it easy for downstream consumers to build
projections without replaying the full event history.

### Mixing Patterns Per Aggregate

Each aggregate in a domain chooses its own storage. Some aggregates can use
standard repositories while others use event sourcing. The decision is
explicit and per-aggregate:

```python
--8<-- "guides/pathways/event-sourcing/002/domain.py:mixing"
```

See the [Architecture Decision](../../concepts/architecture/architecture-decision.md)
guide for criteria on choosing the right pattern per aggregate.
