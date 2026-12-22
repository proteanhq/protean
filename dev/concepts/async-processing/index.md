# Async Message Processing

The Protean Server is an asynchronous message processing engine that handles events, commands, and external messages in your domain. It provides reliable, scalable message consumption with support for multiple subscription types, configuration profiles, and the transactional outbox pattern.

## Overview

When you run `protean server`, Protean starts the **Engine**, an async runtime that:

- **Processes domain events** through event handlers
- **Processes commands** through command handlers
- **Builds projections** through projectors
- **Consumes external messages** through broker subscribers
- **Publishes outbox messages** to message brokers

## Configuration to Use the Server

Protean supports three processing flags that control how work is dispatched and handled:

- `event_processing`: Controls how domain events are processed.
- `command_processing`: Controls how commands are processed.
- `message_processing`: Controls how standalone messages from brokers (such as Redis Streams or Pub/Sub) are handled.

All three flags default to `"async"`. A flag set to `"async"` hands that work to the Protean server, whose background workers process it outside the main request flow. A project created with `protean new` starts with `event_processing = "sync"` and `command_processing = "sync"` in its `domain.toml`. Change either to `"async"` when you run the server.

### Example Configuration

```
# domain.toml
event_processing = "async"
command_processing = "async"

[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"
```

With this configuration, events, commands, and broker messages are all processed asynchronously by the server, enabling scalable, out-of-band handling of all message types.

## Quick Start

```
# Start the server with your domain
protean server --domain=your_domain

# Start with debug logging
protean --log-level DEBUG server --domain=your_domain

# Run in test mode (processes pending events/commands/messages and exits)
protean server --domain=your_domain --test-mode
```

## Key Concepts

### Subscriptions

Subscriptions use the Observer pattern to connect your handlers (observers) to message sources (subjects or publishers). This allows your handlers to automatically receive and react to new messages as they arrive. Protean supports two subscription types:

- **StreamSubscription**: Uses Redis Streams for production workloads with consumer groups, retries, and dead letter queues
- **EventStoreSubscription**: Reads directly from the event store, suitable for projections and event replay

Learn more in [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md).

### Configuration Profiles

Profiles provide pre-configured settings optimized for common use cases:

| Profile      | Subscription Type | Use Case                                    |
| ------------ | ----------------- | ------------------------------------------- |
| `production` | Stream            | High throughput with reliability guarantees |
| `fast`       | Stream            | Low-latency processing                      |
| `batch`      | Stream            | High-volume batch processing                |
| `debug`      | Stream            | Development and debugging                   |
| `projection` | Event Store       | Building read models                        |

Learn more in [Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md).

### Outbox Pattern

With the outbox pattern, Protean delivers messages reliably by:

1. Storing messages and business data in the database as part of a single transaction
1. Publishing messages to the broker in a separate process
1. Guaranteeing at-least-once delivery

Learn more in [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md).

### External Event Dispatch

Events marked `published=True` can be delivered to external brokers for cross-bounded-context communication. The outbox creates additional rows for each external broker, processed independently with stripped metadata envelopes.

Learn more in [External Event Dispatch](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md).

## Pages in this section

- [Engine Architecture](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): How the engine manages subscriptions and lifecycle
- [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md): How handlers connect to message sources
- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): StreamSubscription vs EventStoreSubscription
- [Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Configuring subscriptions with profiles and options
- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): Reliable message publishing
- [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Real-time tracing and the Observatory monitoring server
- [Running the Server](https://docs.proteanhq.com/dev/guides/server/index.md): CLI options and deployment
