# Subscribers

DDD CQRS ES

Subscribers consume messages from external message brokers and other systems outside the domain boundary. They bridge external messaging infrastructure and the domain's internal handling, serving as the entry point for inter-system integration at the messaging level.

Subscribers vs. Event Handlers

**Event handlers** consume domain events from the internal event store and are associated with an aggregate via `part_of`. Use them to react to changes within your bounded context.

**Subscribers** consume raw `dict` payloads from external brokers and are associated with a `stream`. Use them to consume messages from external systems like payment gateways, shipping providers, or third-party webhooks.

See [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) for handling domain events.

For background on how subscribers bridge external systems, see [Subscribers concept](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md).

## Defining a Subscriber

A subscriber is a class that subclasses `Subscriber`:

```
import logging

from protean import Aggregate, Domain, Subscriber
from protean.fields import Float, Identifier, String

logger = logging.getLogger(__name__)

domain = Domain()
domain.config["message_processing"] = "sync"


class Payment(Aggregate):
    order_id: Identifier(required=True)
    amount: Float(required=True)
    status: String(choices=["PENDING", "CONFIRMED", "FAILED"], default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"


class PaymentConfirmationSubscriber(Subscriber, stream="payment_gateway"):  # (1)
    """Consumes payment confirmation messages from an external payment gateway."""

    def __call__(self, payload: dict) -> None:  # (2)
        order_id = payload["order_id"]

        repo = domain.repository_for(Payment)
        payment = repo.find_by(order_id=order_id)
        payment.confirm()  # (3)
        repo.add(payment)


domain.init()

if __name__ == "__main__":
    with domain.domain_context():
        # Create a pending payment
        payment = Payment(order_id="order-123", amount=49.99)
        domain.repository_for(Payment).add(payment)

        # Simulate an external payment gateway publishing a confirmation
        domain.brokers["default"].publish(
            "payment_gateway",
            {"order_id": "order-123", "transaction_id": "txn-789"},
        )

        # Verify payment was confirmed by the subscriber
        updated = domain.repository_for(Payment).get(payment.id)
        print(f"Payment status: {updated.status}")
        assert updated.status == "CONFIRMED"
        print("Payment confirmed successfully!")
```

1. The `Subscriber` base class with `stream="payment_gateway"` declares a subscriber that listens to the `"payment_gateway"` broker stream. The default broker is used since no `broker` parameter is specified.
1. The `__call__` method receives a raw `dict` payload. The structure of the payload depends entirely on what the external system publishes.
1. The subscriber loads the relevant aggregate from the repository, applies business logic, and persists the changes.

## Subscriber Workflow

1. **External System Publishes Message**: An external system sends a message to the broker on a named stream.
1. **Broker Stores Message**: The broker stores the message in the stream for later consumption.
1. **Engine Delivers Messages**: The Protean Engine's broker subscription polls the broker for new messages in batches.
1. **Engine Invokes Subscriber**: For each message, the engine instantiates the subscriber and calls its `__call__` method with the raw `dict` payload.
1. **Subscriber Processes Message**: The subscriber extracts data from the payload and performs business logic.
1. **Load/Update Aggregate**: The subscriber may load and modify aggregates through repositories.
1. **Persist Changes**: Modified aggregates are persisted.
1. **Acknowledge/Nack**: On success, the message is acknowledged. On failure, it is negatively acknowledged for potential reprocessing.

## Configuration Options

The [`Subscriber`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#subscriber) reference lists each class keyword it accepts.

### `stream` (required)

The name of the broker stream this subscriber listens to. This must be specified; omitting it raises an `IncorrectUsageError`.

```
# fragment
class ExternalOrderSubscriber(Subscriber, stream="external_orders"):
    def __call__(self, payload: dict) -> None: ...
```

### `broker` (optional, default: `"default"`)

The name of the broker to use, as configured in the domain configuration. If not specified, the subscriber uses the `"default"` broker. The domain below configures an `analytics` broker next to the default one:

```
from protean import Domain, Subscriber

domain = Domain(
    name="Analytics",
    config={
        "brokers": {
            "default": {"provider": "inline"},
            "analytics": {"provider": "inline"},
        },
    },
)
# Uses the default broker
class OrderSubscriber(Subscriber, stream="order_events"):
    def __call__(self, payload: dict) -> None: ...


# Uses a specific named broker
class AnalyticsSubscriber(Subscriber, stream="analytics_events", broker="analytics"):
    def __call__(self, payload: dict) -> None: ...
```

Note

The broker name must correspond to a broker configured in your domain configuration. If the specified broker has not been configured, Protean will raise a `ConfigurationError` during domain initialization.

See [Brokers](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) for details on configuring brokers.

### `idempotent` (optional, default: `False`)

A broker can deliver the same message more than once. With `idempotent=True`, Protean skips a message the subscriber has already processed:

```
class OrderSubscriber(Subscriber, stream="orders", idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.repository_for(Shipment).add(
            Shipment(order_id=payload["order_id"], items=payload["items"])
        )
```

Protean reads the message id from the payload at `metadata.headers.id`, which every event Protean publishes to a broker carries. It runs `__call__` inside a unit of work and, in the same unit of work, records a marker for the pair of that id and the subscriber's fully-qualified class name. When the same payload arrives again, Protean finds the marker and skips `__call__`. When `__call__` raises, its writes and the marker roll back together, so the next delivery runs it again. Two subscribers on the same stream keep separate markers.

The rollback covers writes made through repositories on the subscriber's `database`. It does not cover a command the subscriber issues with `domain.process` on an event store that writes outside the unit of work, such as Message DB: that call stores the command in the event store at once, and the store keeps it after a rollback. A redelivery after a raise then issues the command again. A `sql` event store that shares the `default` database holds the command until the unit of work commits, so a rollback discards it. It also does not cover side effects outside the database, such as an HTTP call. Write the handlers of such commands, and any such side effects, so that they are safe to repeat.

An idempotent subscriber cannot process a command synchronously when that command saves an event-sourced aggregate on such an event store. The marker is a database write, and the event store commits the command's events on its own connection. The commit raises `IncorrectUsageError` before it stores the aggregate's events. The event store already holds the command by then. `protean check` reports such a subscriber as [`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write). Drop `idempotent=True` and pass the subscriber's name and the message id as the command's `idempotency_key`. Protean then skips a command it has already processed. The key is global, so the name keeps two subscribers of one stream from sharing it:

```
# fragment
class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, payload: dict) -> None:
        message_id = payload["metadata"]["headers"]["id"]
        current_domain.process(
            Deposit(account_id=payload["account_id"], amount=payload["amount"]),
            idempotency_key=f"PaymentSubscriber:{message_id}",
        )
```

The `idempotency_key` needs the Redis idempotency store. See [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md).

An idempotent subscriber runs inside a unit of work, so `broker.publish` does not send the message at once. Protean stores each message the subscriber publishes on its marker, in the same transaction, and sends the message after the commit. A second write then clears the stored messages. A send can fail, or the process can stop before the send. The next delivery then sends the stored messages and skips `__call__`. Delivery of these messages is at least once. The next delivery sends a message again when the process stops after the send and before the clear, or when the clear fails. It also sends a message again when a later send of the same commit fails. The stored messages go out only on a redelivery, and [Exactly-once effect](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect) lists the cases that end the redeliveries.

The broker's own delivery id is never used as the key, because a redelivery can carry a new one. A payload whose `metadata.headers.id` is missing, blank, not a string, or longer than 255 characters is an error for an idempotent subscriber: Protean logs it, does not call `__call__`, and treats the message as failed. The Engine passes the `InsufficientDataError` to `handle_error`. In synchronous mode, `publish` raises it.

Protean registers the marker table only when a projector or subscriber sets `idempotent=True`. Run `protean db setup` to create it before you deploy, or on a database under [schema migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md) run `protean db migrate` and `protean db upgrade`. Without the table, the first delivery fails when it queries the missing table. `protean idempotency cleanup` removes old markers, as it does for projectors.

On the in-memory provider, Protean skips a message whose marker it finds, but it does not stop two concurrent deliveries from both running. A relational provider adds a unique index that stops the second one. See [ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md).

### `database` (optional, default: `"default"`)

The database provider that stores the markers of an `idempotent` subscriber. Use the provider the subscriber writes to, so that the marker and the writes commit in the same transaction. `domain.init()` raises a `ConfigurationError` when an idempotent subscriber names a provider that is not configured, or one with `managed = false`, which has no marker table. Protean ignores this option when `idempotent` is `False`.

## Processing Modes

### Synchronous Processing

When `message_processing` is set to `"sync"`, subscribers are invoked immediately within the `publish()` call. This is useful for development, testing, and simple applications.

```
# domain.toml
message_processing = "sync"
```

In sync mode, when a message is published to a broker stream, the broker looks up all subscribers registered for that stream and invokes them inline before returning.

### Asynchronous Processing

When `message_processing` is set to `"async"` (the default), messages are stored in the broker and processed later by the Protean Engine. This is the recommended mode for production.

```
# domain.toml
message_processing = "async"
```

In async mode, you must run the Protean server to process subscriber messages:

```
protean server
```

The engine creates a broker subscription for each registered subscriber, managing consumer groups, message batching, and acknowledgment automatically.

Learn more in [Server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) and [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md).

## Error Handling

Subscribers support custom error handling through the optional `handle_error` method. This method is called when an exception occurs during message processing, allowing you to implement specialized error handling strategies.

### The `handle_error` Method

You can define a `handle_error` class method in your subscriber to handle exceptions:

```
import logging

from protean import Domain, Subscriber

logger = logging.getLogger(__name__)

domain = Domain(name="Payments")


class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:
        # Processing logic that might raise exceptions
        ...

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        """Custom error handling for message processing failures."""
        logger.error(f"Failed to process payment message: {exc}")
        # Perform recovery: store for retry, notify monitoring, etc.
```

### How It Works

1. When an exception occurs in a subscriber's `__call__` method, the Protean Engine catches it.
1. The engine logs detailed error information including stack traces.
1. The engine calls the subscriber's `handle_error` classmethod, passing:
1. The original exception that was raised
1. The message `dict` being processed when the exception occurred
1. After `handle_error` completes, processing continues with the next message.
1. The failed message is negatively acknowledged for potential reprocessing by the broker.

### Error Handler Failures

If an exception occurs within the `handle_error` method itself, the Protean Engine will catch and log that exception as well, so the message processing pipeline continues to function. This provides an additional layer of resilience:

```
# fragment
@classmethod
def handle_error(cls, exc: Exception, message: dict) -> None:
    try:
        # Error handling logic that might itself fail
        ...
    except Exception as error_exc:
        # The engine will catch and log this secondary exception
        logger.error(f"Error handler failed: {error_exc}")
        # Processing continues regardless
```

### Best Practices

1. Keep error handlers simple, and avoid logic that might itself fail.
1. Use error handlers for logging, notification, and simple recovery.
1. Do not throw exceptions from error handlers unless absolutely necessary.
1. Consider implementing retry logic or dead-letter patterns for persistent failures.

## Patterns

### Payload Validation

Subscribers receive raw dicts from external systems. Validate shape and types before trusting the data. In Python, `bool` is a subclass of `int`, so a check for a number must turn away `True` and `False` first:

```
class PaymentWebhookSubscriber(Subscriber, stream="payments"):
    REQUIRED_FIELDS = ("order_id", "status", "amount")

    def __call__(self, payload: dict) -> None:
        # Validate required fields
        missing = [f for f in self.REQUIRED_FIELDS if f not in payload]
        if missing:
            logger.warning(f"Missing fields {missing}, skipping message")
            return

        # Validate types. bool is a subclass of int, so reject it first.
        amount = payload["amount"]
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            logger.warning(f"Invalid amount type: {type(amount)}")
            return

        # Safe to process
        current_domain.process(
            RecordPayment(
                order_id=payload["order_id"],
                status=payload["status"],
                amount=amount,
            )
        )
```

### Accessing Message Context

The Protean Engine sets `g.message_in_context` during subscriber processing, using the same mechanism as event and command handlers. This gives subscribers access to the message ID and stream name, useful for idempotency checks, audit logging, and debugging:

```
import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Identifier, List, String, Text
from protean.utils.globals import current_domain, g
from protean.utils.query import Q

logger = logging.getLogger(__name__)
class OrderSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        msg = g.message_in_context

        # Use the message ID for idempotency
        message_id = msg.metadata.headers.id
        repo = current_domain.repository_for(ProcessedMessage)
        if repo.exists(Q(message_id=message_id)):
            logger.info(f"Already processed {message_id}, skipping")
            return

        # Process the message
        current_domain.process(
            CreateShipment(order_id=payload["order_id"], items=payload["items"])
        )

        # Record that we processed this message
        repo.add(ProcessedMessage(message_id=message_id))
```

The context `Message` wraps the broker metadata:

| Attribute                     | Description                                                                                                                                                                |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `msg.metadata.headers.id`     | The message identifier: the source message's ID when the payload carries one at `metadata.headers.id` (as messages Protean publishes do), otherwise the broker-assigned ID |
| `msg.metadata.headers.stream` | The broker stream from which the message was consumed                                                                                                                      |
| `msg.data`                    | The raw payload `dict`                                                                                                                                                     |

Because this is the same `message_in_context` used for domain events and commands, any command the subscriber dispatches via `domain.process()` automatically inherits this message ID as its `causation_id`. That `causation_id` links the full trace chain back to the original external message. Protean also preserves the `correlation_id` from the source service automatically, so the causal chain stays connected across service boundaries.

The context is automatically set before `__call__` is invoked and cleaned up afterward, even if the subscriber raises an exception.

For a complete guide on how correlation and causation IDs flow across service boundaries, see [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#service-boundary-handling).

## Subscribers vs. Event Handlers

| Aspect                | Event Handler                                  | Subscriber                                  |
| --------------------- | ---------------------------------------------- | ------------------------------------------- |
| **Base**              | `EventHandler`                                 | `Subscriber`                                |
| **Message source**    | Internal event store                           | External message broker                     |
| **Association**       | `part_of` an aggregate                         | `stream` on a broker                        |
| **Payload type**      | Typed domain event objects                     | Raw `dict` payloads                         |
| **Dispatch**          | `@handle(EventClass)` per event type           | Single `__call__(payload)` for all messages |
| **Processing config** | `event_processing`                             | `message_processing`                        |
| **Use case**          | React to domain changes within bounded context | Consume messages from external systems      |

Use **event handlers** when you need to react to events raised by aggregates within your domain. Use **subscribers** when you need to integrate with external systems that publish messages to a broker.

## Complete Example

Below is a comprehensive example showing two subscribers processing webhooks from different external systems, a payment gateway and a shipping provider:

```
import logging

from protean import Aggregate, Domain, Subscriber
from protean.fields import Float, String

logger = logging.getLogger(__name__)

domain = Domain()
domain.config["message_processing"] = "sync"


class Order(Aggregate):
    customer_email: String(max_length=255, required=True)
    total_amount: Float(required=True)
    status: String(
        choices=["PENDING", "PAID", "SHIPPED", "CANCELLED"], default="PENDING"
    )

    def mark_paid(self):
        self.status = "PAID"


class PaymentWebhookSubscriber(Subscriber, stream="payment_gateway"):  # (1)
    """Processes payment webhook notifications from an external gateway.

    This subscriber listens to the `payment_gateway` broker stream and updates
    order status when payments are confirmed.
    """

    def __call__(self, payload: dict) -> None:  # (2)
        order_id = payload["order_id"]
        status = payload["status"]

        if status == "SUCCESS":
            repo = domain.repository_for(Order)
            order = repo.get(order_id)
            order.mark_paid()
            repo.add(order)

            logger.info(f"Order {order_id} marked as paid")

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:  # (3)
        """Handle processing errors gracefully."""
        order_id = message.get("order_id", "unknown")
        logger.error(f"Failed to process payment for order {order_id}: {exc}")


class ShippingUpdateSubscriber(
    Subscriber, stream="shipping_updates", broker="default"
):  # (4)
    """Processes shipping status updates from an external logistics provider."""

    def __call__(self, payload: dict) -> None:
        order_id = payload["order_id"]

        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.status = "SHIPPED"
        repo.add(order)

        logger.info(f"Order {order_id} marked as shipped")


if __name__ == "__main__":
    domain.init()

    with domain.domain_context():
        # Create an order
        order = Order(customer_email="alice@example.com", total_amount=149.99)
        domain.repository_for(Order).add(order)
        print(f"Order created: {order.id} (status: {order.status})")

        # Simulate external payment gateway confirming payment
        domain.brokers["default"].publish(
            "payment_gateway",
            {
                "order_id": str(order.id),
                "status": "SUCCESS",
                "transaction_id": "txn-42",
            },
        )

        # Verify order is now paid
        updated = domain.repository_for(Order).get(order.id)
        print(f"After payment webhook: status={updated.status}")
        assert updated.status == "PAID"

        # Simulate external shipping provider sending an update
        domain.brokers["default"].publish(
            "shipping_updates",
            {"order_id": str(order.id), "tracking_number": "TRACK-12345"},
        )

        # Verify order is now shipped
        updated = domain.repository_for(Order).get(order.id)
        print(f"After shipping webhook: status={updated.status}")
        assert updated.status == "SHIPPED"

        print("\nAll webhooks processed successfully!")
```

1. `PaymentWebhookSubscriber` listens to the `"payment_gateway"` stream on the default broker.
1. The `__call__` method receives the raw webhook payload, extracts the order ID and status, and updates the order accordingly.
1. The `handle_error` classmethod provides custom error handling. If `__call__` raises an exception, this method is invoked with the exception and the original message.
1. `ShippingUpdateSubscriber` listens to a different stream (`"shipping_updates"`), demonstrating that multiple subscribers can coexist, each consuming from their own stream.

______________________________________________________________________

See also

**Concept overview:** [Subscribers](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md): Anti-corruption layer for external message consumption.

**Patterns:**

- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Patterns for integrating with external bounded contexts.
- [Connecting Concepts Across Domains](https://docs.proteanhq.com/dev/patterns/connect-concepts-across-domains/index.md): Bridging domain boundaries with shared concepts.
