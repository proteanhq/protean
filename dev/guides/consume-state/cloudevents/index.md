# CloudEvents Interoperability

CQRS ES

Here is how to send an event to another system as a [CloudEvent](https://cloudevents.io/), and how to read a CloudEvent that another system sends. To learn how events cross the boundary of a domain, see [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#events-help-preserve-context-boundaries).

## Create a CloudEvent

Create a `Message` from the event, and call `to_cloudevent()`:

```
from protean import Aggregate, Domain, Event
from protean.fields import auto
from protean.utils.eventing import Message

domain = Domain(name="MyApp")
domain.config["source_uri"] = "https://orders.example.com"


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    total: float


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float

    def place(self):
        self.raise_(
            OrderPlaced(
                order_id=self.order_id, customer_id=self.customer_id, total=self.total
            )
        )


domain.init()

with domain.domain_context():
    order = Order(order_id="abc123", customer_id="cust-456", total=99.99)
    order.place()
    event = order._events[0]

    # Create a message from a domain event (as usual)
    message = Message.from_domain_object(event)

    # Serialize to CloudEvents format
    cloud_event = message.to_cloudevent()
```

The result is a dict in the CloudEvents v1.0 JSON format:

```
{
    "specversion": "1.0",
    "id": "myapp::order-abc123-0.1",
    "type": "MyApp.OrderPlaced.v1",
    "source": "https://orders.example.com",
    "time": "2026-03-02T10:30:00+00:00",
    "subject": "abc123",
    "datacontenttype": "application/json",
    "proteankind": "EVENT",
    "proteanchecksum": "sha256...",
    "sequence": "0.1",
    "proteansequencetype": "DotNotation",
    "data": {
        "order_id": "abc123",
        "customer_id": "cust-456",
        "total": 99.99
    }
}
```

Protean leaves out an attribute that has no value. This event was raised outside a command handler, so it has no `proteancorrelationid` and no `proteancausationid`.

The to_cloudevent reference lists every attribute and the metadata it comes from. To add an attribute of your own, [write a message enricher](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md).

## Set the source of your events

Set `source_uri` in the domain configuration. Other systems use it to tell which service sent an event:

domain.toml

```
source_uri = "https://orders.example.com"
```

[`source_uri`](https://docs.proteanhq.com/dev/reference/configuration/#source_uri) states the value that Protean uses without this setting.

## Read a CloudEvent

Parse the JSON body, and pass the dict to `Message.from_cloudevent()`:

```
import json

from protean.utils.eventing import Message

# The raw JSON body that a subscriber or API endpoint receives
body = json.dumps(cloud_event)

cloud_event_dict = json.loads(body)
message = Message.from_cloudevent(cloud_event_dict)
```

A CloudEvent without `specversion`, `id`, `type` or `source` raises `ValueError`, and so does a `specversion` other than `"1.0"`. The from_cloudevent reference states where each attribute goes in the message.

### Read an event from another system

Read the payload from `message.data`, and the source and subject from `message.metadata.extensions`. Then issue a command of your own domain:

```
# fragment
class ImportedOrder(Aggregate):
    external_id: str
    source: str
    subject: str | None = None


class ImportOrder(Command, part_of=ImportedOrder):
    external_id: str
    source: str
    subject: str | None = None


class ExternalOrderSubscriber(Subscriber, stream="external-orders"):
    def __call__(self, payload: dict) -> None:
        message = Message.from_cloudevent(payload)

        # Access the event data
        order_id = message.data["order_id"]

        # Access CloudEvents-specific attributes
        assert message.metadata is not None  # from_cloudevent() always sets it
        source = message.metadata.extensions["ce_source"]
        subject = message.metadata.extensions.get("ce_subject")

        # Translate into a domain command
        current_domain.process(
            ImportOrder(external_id=order_id, source=source, subject=subject)
        )
```

### Rebuild a Protean event

When the event class is registered in your domain under the same type string, call `to_domain_object()` to get the event:

```
message = Message.from_cloudevent(cloud_event_dict)

# If the type is registered in this domain, reconstruct the event
with domain.domain_context():
    event = message.to_domain_object()
```

## Check that nothing is lost

Convert an event to a CloudEvent and back, and compare the two messages:

```
original = Message.from_domain_object(event)
ce = original.to_cloudevent()

# ... send over the wire ...

restored = Message.from_cloudevent(ce)
assert restored.data == original.data

sent, received = original.metadata, restored.metadata
assert sent is not None and received is not None
assert received.headers.id == sent.headers.id
assert sent.domain is not None and received.domain is not None
assert received.domain.correlation_id == sent.domain.correlation_id
```

When you call `to_cloudevent()` on a message you received, Protean sets `source` again and leaves out `subject`. [`source_uri`](https://docs.proteanhq.com/dev/reference/configuration/#source_uri) lists the values that `source` can take. The original values are in the `ce_source` and `ce_subject` keys of `message.metadata.extensions`.

______________________________________________________________________

Related

- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): How `correlation_id` and `causation_id` flow through causal chains.
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): How to attach custom metadata to events and commands.
- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): The subscriber / anti-corruption layer pattern.
- [CloudEvents as a Boundary Contract](https://docs.proteanhq.com/dev/patterns/cloudevents-interoperability/index.md): When and why to use CloudEvents at system boundaries.
