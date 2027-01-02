# Dispatching Published Events to External Brokers

Here is how to deliver `published=True` domain events to external message brokers, so other bounded contexts and partner systems can consume them.

For the architectural rationale and trade-off analysis, see [Publishing Events to External Brokers](https://docs.proteanhq.com/dev/patterns/publishing-events-to-external-brokers/index.md).

______________________________________________________________________

## Prerequisites

- A running Protean domain with the outbox enabled (`enabled = true` under `[outbox]`)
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

Protean sends an event without `published=True` only to the internal broker. Keep an event internal when it is a detail of your own domain:

```
class OrderPacked(Event, part_of=Order):
    order_id: OrderId
```

______________________________________________________________________

## 2. Configure the external broker

Define the external broker beside your internal broker in `domain.toml`, and name it in `external_brokers` under `[outbox]`:

```
# domain.toml
[server]
default_subscription_type = "stream"     # Handlers read from the internal broker

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"

[brokers.partner_events]
provider = "redis"
URI = "redis://partner-redis:6379/0"

[outbox]
enabled = true                           # Turns on the outbox
broker = "default"                       # Internal broker
external_brokers = ["partner_events"]    # External broker(s) for published events
messages_per_tick = 50
tick_interval = 1
```

Use any supported broker adapter for the external broker: Redis Streams, Redis PubSub or a custom broker.

When a Unit of Work commits a published event, Protean writes one outbox row for the internal broker and one for each external broker. An event without `published=True` gets only the internal row.

For a state-based aggregate on a database with transactions, Protean writes the rows in the same transaction as the aggregate. The events of an event-sourced aggregate go to the event store first. Unless the event store shares the aggregate's database transaction, a crash or a failed save can leave a stored event without its outbox rows. [The event store is the durable anchor](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/#the-event-store-is-the-durable-anchor) explains when this happens, and [reconciliation](https://docs.proteanhq.com/dev/guides/server/outbox/#recover-from-a-crash-reconciliation) rebuilds the missing rows.

______________________________________________________________________

## 3. Set up the outbox table

If you haven't already, create the outbox table:

```
protean db setup --domain my_domain
```

The outbox table includes a `target_broker` column that routes each row to the correct processor.

______________________________________________________________________

## 4. Start the server

```
protean --log-level DEBUG server --domain=my_domain
```

The Engine creates one `OutboxProcessor` per broker per managed database provider that an aggregate is stored in. With one database and two brokers (internal + one external), the debug log shows one line for each processor:

```
[debug    ] engine.creating_outbox_processor [protean.server.engine] processor=outbox-processor-default-to-default
[debug    ] engine.creating_external_outbox_processor [protean.server.engine] processor=outbox-processor-default-to-partner_events-external
```

______________________________________________________________________

## 5. Verify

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

[Priority lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md) apply only to the internal row. The external processor publishes every event to the stream category of the event's aggregate, such as `myapp::order`.

______________________________________________________________________

## What the external consumer receives

The external envelope strips internal metadata. A published `OrderShipped` event arrives in this form:

```
{
  "data": {
    "order_id": "060aa532-e604-4f68-92f0-836300772789",
    "shipped_at": "2027-01-01T22:06:28.487038+00:00",
    "tracking_number": "1Z999AA10123456784"
  },
  "metadata": {
    "headers": {
      "id": "myapp::order-060aa532-e604-4f68-92f0-836300772789-0.1",
      "time": "2027-01-01T22:06:28.487077+00:00",
      "type": "MyApp.OrderShipped.v1",
      "stream": "myapp::order-060aa532-e604-4f68-92f0-836300772789",
      "traceparent": null,
      "idempotency_key": null,
      "deadline": null
    },
    "domain": {
      "fqn": "myapp.orders.OrderShipped",
      "kind": "EVENT",
      "origin_stream": null,
      "stream_category": "myapp::order",
      "version": 1,
      "sequence_id": "0.1",
      "correlation_id": "02b39459cbb748469012e0b4e5bda7c0",
      "causation_id": "2b8f2193-470d-4768-9349-70fa8c7a38fc"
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

Fields like `expected_version`, `asynchronous`, `priority`, and `event_store` positions are removed. The `extensions` key appears only when an [enricher](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md) adds a value. Consumers should use `headers.id` as the deduplication key.

______________________________________________________________________

## Read the event in the consuming domain

In the `domain.toml` of the domain that receives the event, give the `default` broker the URI of the producer's external broker:

```
# domain.toml of the Fulfillment domain
[brokers.default]
provider = "redis"
URI = "redis://partner-redis:6379/0"     # Same URI as the producer's external broker
```

Write a subscriber that names this broker and the producer's stream. It checks the event type, and it turns the event into a command of its own domain:

```
# In the Fulfillment domain
fulfillment = Domain(name="Fulfillment")


class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str
    tracking_number: str | None = field(max_length=50, default=None)


class CreateShipment(Command, part_of=Shipment):
    order_id: str
    tracking_number: str | None = field(max_length=50, default=None)


class OrderEventSubscriber(Subscriber, broker="default", stream="myapp::order"):
    def __call__(self, payload: dict) -> None:
        event_type = payload.get("metadata", {}).get("headers", {}).get("type", "")
        if event_type == "MyApp.OrderShipped.v1":
            data = payload.get("data", {})
            fulfillment.process(
                CreateShipment(
                    order_id=data["order_id"],
                    tracking_number=data["tracking_number"],
                )
            )
```

Start the consuming domain's server, which reads the stream and calls the subscriber:

```
protean server --domain=fulfillment
```

A broker can deliver the same message twice. This subscriber then creates a second shipment. Before you process the command, check whether you already handled `headers.id`. [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md) shows how to record the messages you handled.

The subscriber reads the event as a `dict`, so the consuming domain does not import the producer's event classes. [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md) gives the reasons for this translation.

______________________________________________________________________

## Multiple external brokers

List every external broker in `external_brokers`:

```
[server]
default_subscription_type = "stream"

[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"

[brokers.fulfillment_broker]
provider = "redis"
URI = "redis://fulfillment-redis:6379/0"

[brokers.analytics_broker]
provider = "redis"
URI = "redis://analytics-redis:6379/0"

[outbox]
enabled = true
broker = "default"
external_brokers = ["fulfillment_broker", "analytics_broker"]
```

Each published event gets one outbox row per broker. The Engine processes and retries each row independently:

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
