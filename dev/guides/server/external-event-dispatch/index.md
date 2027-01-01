# Dispatching Published Events to External Brokers

Here is how to deliver `published=True` domain events to external message brokers, so other bounded contexts and partner systems can consume them.

For the architectural rationale and trade-off analysis, see [Publishing Events to External Brokers](https://docs.proteanhq.com/dev/patterns/publishing-events-to-external-brokers/index.md).

______________________________________________________________________

## Prerequisites

- A running Protean domain with the outbox enabled (`default_subscription_type = "stream"`)
- At least one event marked `published=True`
- An external broker configured in `domain.toml`

______________________________________________________________________

## 1. Mark events as published

Add `published=True` to any event that is part of your bounded context's public API:

```
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    status: str = field(max_length=20, default="PLACED")

    def ship(self, tracking_number: str) -> None:
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                shipped_at=datetime.datetime.now(datetime.UTC),
                tracking_number=tracking_number,
            )
        )


class OrderShipped(Event, part_of=Order, published=True):
    order_id: OrderId
    shipped_at: datetime.datetime
    tracking_number: str | None = field(max_length=50, default=None)
```

Events without `published=True` are dispatched only to the internal broker.

______________________________________________________________________

## 2. Register the external broker

Define the external broker alongside your internal broker in `domain.toml`:

```
[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"

[brokers.partner_events]
provider = "redis"
URI = "redis://partner-redis:6379/0"
```

The external broker can be any supported broker adapter (Redis Streams, Redis PubSub, or a custom broker).

______________________________________________________________________

## 3. Configure external dispatch

Add `external_brokers` to the `[outbox]` section:

```
[outbox]
broker = "default"                       # Internal broker (existing)
external_brokers = ["partner_events"]    # NEW: external broker(s)
messages_per_tick = 50
tick_interval = 1
```

You can list multiple external brokers:

```
external_brokers = ["fulfillment_broker", "analytics_broker"]
```

Each published event will create one outbox row per external broker.

______________________________________________________________________

## 4. Set up the outbox table

If you haven't already, create the outbox table:

```
protean db setup --domain my_domain
```

The outbox table includes a `target_broker` column that routes each row to the correct processor.

______________________________________________________________________

## 5. Start the server

```
protean --log-level DEBUG server --domain=my_domain
```

The Engine creates one `OutboxProcessor` per broker per managed database provider that an aggregate is stored in. With one database and two brokers (internal + one external), the debug log shows one line for each processor:

```
[debug    ] engine.creating_outbox_processor [protean.server.engine] processor=outbox-processor-default-to-default
[debug    ] engine.creating_external_outbox_processor [protean.server.engine] processor=outbox-processor-default-to-partner_events-external
```

______________________________________________________________________

## 6. Verify

Raise a published event through your normal domain flow. Each processor publishes its own row and logs an `outbox.message_published` line, so the event appears twice:

```
[debug    ] outbox.batch_fetched           [protean.server.outbox_processor] count=1
[debug    ] outbox.broker_published        [protean.server.outbox_processor] broker_message_id=1766360113428-0 message_id=myapp::o
[debug    ] outbox.message_published       [protean.server.outbox_processor] message_id=myapp::o stream=myapp::order-5df966ff-6756-47d3-841e-233bf694a6fd
[info     ] outbox.batch_completed         [protean.server.outbox_processor] failed=0 released=0 successful=1 total=1
[debug    ] outbox.batch_fetched           [protean.server.outbox_processor] count=1
[debug    ] outbox.broker_published        [protean.server.outbox_processor] broker_message_id=1766360113431-0 message_id=myapp::o
[debug    ] outbox.message_published       [protean.server.outbox_processor] message_id=myapp::o stream=myapp::order-5df966ff-6756-47d3-841e-233bf694a6fd
[info     ] outbox.batch_completed         [protean.server.outbox_processor] failed=0 released=0 successful=1 total=1
```

Each line also starts with a timestamp, and `message_id` holds the first eight characters of the message ID. The [outbox events table](https://docs.proteanhq.com/dev/reference/logging/#proteanserveroutbox_processor) lists the events the processor logs.

Both rows advance through the outbox lifecycle independently. If the external broker is temporarily down, the internal row publishes successfully while the external row retries on its own schedule.

______________________________________________________________________

## What the external consumer receives

The external envelope strips internal metadata. A published `OrderShipped` event arrives as:

```
{
  "data": {
    "order_id": "ord-123",
    "shipped_at": "2026-03-05T10:30:00Z",
    "tracking_number": "1Z999AA10123456784"
  },
  "metadata": {
    "headers": {
      "id": "evt-abc-123",
      "type": "MyApp.Order.v1.OrderShipped.v1",
      "time": "2026-03-05T10:30:00.123456Z",
      "stream": "myapp::order-ord-123"
    },
    "domain": {
      "fqn": "myapp.orders.OrderShipped",
      "kind": "EVENT",
      "version": 1,
      "sequence_id": 3,
      "correlation_id": "corr-xyz",
      "causation_id": "cmd-456",
      "stream_category": "myapp::order"
    },
    "envelope": {
      "specversion": "1.0"
    },
    "extensions": {
      "tenant_id": "acme-corp"
    }
  }
}
```

Fields like `expected_version`, `asynchronous`, `priority`, and `event_store` positions are removed. Consumers should use `headers.id` as the deduplication key.

______________________________________________________________________

## Multiple external brokers

When you configure multiple external brokers, each published event creates one outbox row per external broker. Each row is processed and retried independently:

```
[outbox]
external_brokers = ["fulfillment_broker", "analytics_broker"]
```

```
Published event: OrderShipped
├── Row 1: target_broker = "default"            → internal handlers
├── Row 2: target_broker = "fulfillment_broker" → fulfillment BC
└── Row 3: target_broker = "analytics_broker"   → analytics pipeline
```

______________________________________________________________________

## Monitoring

External outbox processors emit distinct trace events:

| Trace Event                 | Meaning                                 |
| --------------------------- | --------------------------------------- |
| `outbox.published`          | Internal message published successfully |
| `outbox.failed`             | Internal message publish failed         |
| `outbox.external_published` | External message published successfully |
| `outbox.external_failed`    | External message publish failed         |

Use these in the Observatory dashboard or your monitoring system to track external dispatch health independently from internal processing.

______________________________________________________________________

## Validation warning

If your domain has events with `published=True` but no `external_brokers` configured, Protean logs a warning during domain initialization:

```
WARNING: Domain has published events but no external_brokers configured
in outbox settings. Published events will only be dispatched internally.
```

This is a reminder, not an error. You can use `published=True` purely as a semantic marker (for IR generation or documentation) without configuring external brokers.

______________________________________________________________________

## Next steps

- [Publishing Events to External Brokers](https://docs.proteanhq.com/dev/patterns/publishing-events-to-external-brokers/index.md): Pattern: architecture, trade-offs, and anti-patterns
- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): How the transactional outbox works
- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): The consumer side: subscribers as anti-corruption layers
- [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Full configuration reference
