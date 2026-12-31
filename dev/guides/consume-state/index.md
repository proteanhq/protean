# React to Changes

DDD CQRS ES

The reactive layer responds to state changes that have already happened. It carries changes across aggregates, updates read-optimized views, coordinates multi-step processes, and connects to external systems. None of this work couples back to the code that produced the original change.

## Core Concepts

### Event Handlers

Event handlers consume domain events and orchestrate side effects, syncing state across aggregates, sending notifications, or triggering downstream processes. They follow a fire-and-forget pattern and operate within their own transaction boundaries.

[Learn more about event handlers →](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md)

### Process Managers

Process managers coordinate multi-step business processes that span multiple aggregates. They react to events, maintain their own state, and issue commands to drive other aggregates forward.

[Learn more about process managers →](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md)

### Projections CQRS ES

Projections are read-optimized, denormalized views built from domain events. They provide fast query access without loading full aggregate graphs, forming the read side of CQRS.

[Learn more about projections →](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)

### Projectors CQRS ES

Projectors are specialized event handlers responsible for maintaining projections. They listen to domain events and update projection data, so the read side of CQRS reflects the changes made on the write side.

[Learn more about projectors →](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md)

### Rebuild a Projection CQRS ES

Replay the stored events through a changed projector. Rebuild the projection in place, or build a new one beside it and switch the readers.

[Learn more about rebuilding a projection →](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md)

### Query Handlers CQRS ES

Query handlers process named read intents (queries) and return results from projections. They are the read-side counterpart of command handlers, dispatched via `domain.dispatch(query)`.

[Learn more about query handlers →](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)

### Subscribers

Subscribers consume messages from external message brokers and other systems outside the domain boundary. They serve as an anti-corruption layer, translating external data into domain operations.

[Learn more about subscribers →](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)

### CloudEvents Interoperability CQRS ES

Some events cross system boundaries to external APIs, Kafka topics, webhooks, or other Protean domains. For those events, CloudEvents serialization translates between Protean's internal metadata and the standard format. Protean is a compliant CloudEvents v1.0 producer and consumer.

[Learn more about CloudEvents interoperability →](https://docs.proteanhq.com/dev/guides/consume-state/cloudevents/index.md)

### Event Upcasting CQRS ES

When event schemas evolve, upcasters transform old event versions to match the current schema during replay. This is essential for long-lived event-sourced systems.

[Learn more about event upcasting →](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md)

See also

[Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md): how messages are organized and routed through named streams.
