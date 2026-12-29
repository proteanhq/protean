---
name: subscriber
description: Define a Protean subscriber, a domain element that consumes messages from external message brokers and acts as an anti-corruption layer at the domain boundary. Subscribers listen to named broker streams, receive raw dict payloads (not typed domain events), and translate external data into domain operations. Unlike event handlers which react to internal domain events, subscribers react to messages arriving from outside the bounded context via external message brokers. Use when you need to consume external webhook messages, process messages from an external broker, integrate with an external system via messaging, translate external events into domain commands, build an anti-corruption layer, or when the user asks to "create a subscriber", "add a webhook handler", "consume external events", "listen to a broker stream", "integrate with an external service", or "add an anti-corruption layer".
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - SUBSCRIBER_NO_STREAMS
    - ES_APPEND_MIXED_WITH_DATABASE_WRITE
---

# Subscriber

A subscriber consumes messages that another system publishes on a broker stream, and translates each one into an action in this domain. This skill defines subscribers and their options.

## How subscribers differ from event handlers

| Aspect | Event Handler | Subscriber |
|--------|--------------|------------|
| **Base class** | `EventHandler` | `Subscriber` |
| **Message source** | Internal event store | External message broker |
| **Association** | `part_of` an aggregate or `stream_category` | `stream` on a broker |
| **Payload type** | Typed domain event objects | Raw `dict` payloads |
| **Dispatch** | `@handle(EventClass)` per event type | Single `__call__(payload)` for all messages |
| **Processing config** | `event_processing` | `message_processing` |
| **Use case** | React to domain changes within bounded context | Consume messages from external systems |

## Basic structure

```python
from decimal import Decimal

from protean import Aggregate, Command, Domain, Subscriber
from protean.fields import field

domain = Domain()
domain.config["message_processing"] = "sync"

class Payment(Aggregate):
    order_id: str
    amount: Decimal = field(precision=19, scale=4)
    status: str = field(max_length=20, default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"

class PaymentConfirmationSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:
        order_id = payload["order_id"]
        repo = domain.repository_for(Payment)
        payment = repo.find_by(order_id=order_id)
        payment.confirm()
        repo.add(payment)
```

## Key rules

1. **stream is required**: Every subscriber must specify a stream: `class MySubscriber(Subscriber, stream="payment_gateway")`
2. **Implement __call__**: Subscribers receive messages via `__call__(self, payload: dict)`, not `@handle`
3. **Payload is always a raw dict**: External broker messages arrive as plain Python dicts, not typed events
4. **broker defaults to "default"**: Optionally specify broker: `class MySubscriber(Subscriber, stream="...", broker="my_broker")`
5. **Use message_processing for sync mode**: `domain.config["message_processing"] = "sync"` (NOT `event_processing`)
6. **No return values**: Subscribers follow fire-and-forget, return values are discarded
7. **One subscriber per stream**: Each subscriber class handles all messages on its stream
8. **Anti-corruption layer**: Translate external schemas into domain language at the subscriber boundary

## Subscriber options

| Option | Purpose | Required |
|--------|---------|----------|
| `stream` | Name of the external broker stream to consume | Yes |
| `broker` | Broker name (defaults to `"default"`) | No |
| `idempotent` | Skip a redelivered payload, keyed on its `metadata.headers.id` (defaults to `False`) | No |
| `database` | Database provider for the idempotency marker (defaults to `"default"`) | No |
| `suppress_checks` | Diagnostic codes to suppress for this subscriber | No |

## Quick example: Multiple subscribers

```python
class Order(Aggregate):
    status: str = field(max_length=20, default="PENDING")
    tracking_number: str | None = field(max_length=50, default=None)

    def mark_paid(self):
        self.status = "PAID"

    def mark_shipped(self, tracking_number: str):
        self.status = "SHIPPED"
        self.tracking_number = tracking_number

class PaymentWebhookSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:
        if payload["status"] == "SUCCESS":
            order = domain.repository_for(Order).get(payload["order_id"])
            order.mark_paid()
            domain.repository_for(Order).add(order)

class ShippingUpdateSubscriber(Subscriber, stream="shipping_updates", broker="default"):
    def __call__(self, payload: dict) -> None:
        order = domain.repository_for(Order).get(payload["order_id"])
        order.mark_shipped(payload["tracking_number"])
        domain.repository_for(Order).add(order)
```

## Quick example: Anti-corruption layer

```python
class Customer(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=254)

class RegisterCustomer(Command, part_of="Customer"):
    customer_id: str
    name: str = field(max_length=100)
    email: str = field(max_length=254)

class ERPUserSubscriber(Subscriber, stream="erp_user_events"):
    """Translates external ERP format into domain commands."""

    def __call__(self, payload: dict) -> None:
        if payload.get("event_type") == "user.created":
            data = payload["data"]
            command = RegisterCustomer(
                customer_id=data["userId"],
                name=f"{data['firstName']} {data['lastName']}",
                email=data["emailAddress"],
            )
            domain.process(command)
```

## Error handling

Override `handle_error` classmethod for custom error recovery during async processing:

```python
import logging

logger = logging.getLogger(__name__)

class InventorySubscriber(Subscriber, stream="inventory_updates"):
    def __call__(self, payload: dict) -> None:
        # ... processing logic ...
        pass

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        logger.error("Inventory update failed: %s", exc)
```

## Common mistakes

### Missing stream parameter

```python
# fragment
class MySubscriber(Subscriber):  # Wrong! Missing stream
    def __call__(self, payload: dict) -> None:
        pass
```

Instead: Always specify stream.

A subscriber with no stream has nothing to consume, so it never registers.
The class statement succeeds, and `domain.init()` raises `IncorrectUsageError`
when it registers the class, with the message "Subscriber `MySubscriber` needs to be associated with a
stream". `check` reports the same problem as `SUBSCRIBER_NO_STREAMS`, which it
can only see in materialized IR that was loaded or hand-edited after the
stream was removed.

### Idempotent subscriber that processes a command synchronously

```python
# fragment
class PaymentReceivedSubscriber(Subscriber, stream="payments", idempotent=True):  # Wrong with an event-sourced Account
    def __call__(self, payload: dict) -> None:
        current_domain.process(Deposit(account_id=payload["account_id"]), asynchronous=False)
```

An idempotent subscriber writes its marker in the same Unit of Work as the command
it processes synchronously. When the command's aggregate is event-sourced and the
event store commits on its own connection, the commit refuses the mix and raises
`IncorrectUsageError`. `check` reports this as `ES_APPEND_MIXED_WITH_DATABASE_WRITE`,
an error that fails the check at every `[lint].level`.

Instead: drop `idempotent=True` and pass the subscriber's name and the broker
message's id as the command's `idempotency_key`.

## Detailed references

### Core Concepts
- [Basic Subscriber](references/basic-subscriber.md): Simple single-stream subscriber
- [Anti-corruption Layer](references/anti-corruption-layer.md): Translating external schemas into domain commands
- [Error Handling](references/error-handling.md): Custom error recovery with handle_error
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete Examples
- [Simple Subscriber](assets/subscriber_simple/domain.py): Basic payment confirmation subscriber
- [Domain Interaction](assets/subscriber_domain_interaction/domain.py): Subscriber updating aggregates through repositories
- [Multiple Streams](assets/subscriber_multiple_streams/domain.py): Multiple subscribers on different streams
- [Error Handling](assets/subscriber_error_handling/domain.py): Custom handle_error classmethod
- [Anti-corruption Layer](assets/subscriber_anti_corruption/domain.py): Translating external events to domain commands

### Related Skills
- `event-handler`: Compare/contrast: event handlers consume internal domain events, subscribers consume external broker messages
- `aggregate`: Subscribers often load and update aggregates through repositories
- `command`: Subscribers commonly translate external messages into domain commands
- `command-handler`: Subscribers often dispatch commands for processing

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
