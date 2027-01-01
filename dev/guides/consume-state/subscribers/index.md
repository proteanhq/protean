# Subscribers

DDD CQRS ES

Here is how to write the class that receives messages from a broker, such as payment updates from another system. To learn what a subscriber is responsible for, see [Subscribers](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md). To react to an event of your own domain, [write an event handler](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md).

## Define a subscriber

Subclass `Subscriber`, and name the broker stream in `stream`. Write a `__call__` method that takes the payload:

```
import logging

from protean import Aggregate, Domain, Subscriber
from protean.fields import auto, field

logger = logging.getLogger(__name__)

domain = Domain()
domain.config["message_processing"] = "sync"


type PaymentId = str


class Payment(Aggregate):
    payment_id: PaymentId = auto(identifier=True)
    order_id: str
    amount: float
    status: str = field(choices=["PENDING", "CONFIRMED", "FAILED"], default="PENDING")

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
        updated = domain.repository_for(Payment).get(payment.payment_id)
        print(f"Payment status: {updated.status}")
        assert updated.status == "CONFIRMED"
        print("Payment confirmed successfully!")
```

1. The subscriber reads the `payment_gateway` stream of the default broker.
1. The payload is a `dict`. The external system decides its structure.
1. The subscriber loads the aggregate, calls its method, and saves it.

The Subscriber reference lists every class keyword.

## Read from another broker

Configure the broker, and name it in `broker`:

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

A name that is not configured makes `domain.init()` raise `ConfigurationError`. [Brokers](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) shows how to configure each broker.

## Check the payload

Check the fields and their types before you use them. In Python, `bool` is a subclass of `int`, so refuse `True` and `False` before you check for a number:

```
class Payment(Aggregate):
    order_id: str
    status: str = field(max_length=20)
    amount: float


class RecordPayment(Command, part_of=Payment):
    order_id: str
    status: str = field(max_length=20)
    amount: float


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

## Skip a message that arrives twice

Set `idempotent=True`. Protean then records each message it processed, and skips the message when it arrives again:

```
class Shipment(Aggregate):
    order_id: str
    items: list[str] = field(default_factory=list)


class OrderSubscriber(Subscriber, stream="orders", idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.repository_for(Shipment).add(
            Shipment(order_id=payload["order_id"], items=payload["items"])
        )
```

1. Check that the payload carries an id at `metadata.headers.id`. Every event that Protean publishes to a broker has one. A payload without an id fails.
1. Set `database` to the database that the subscriber writes to. Leave it out when that is the `default` database.
1. Create the table that holds the records. Run `protean db setup`, or `protean db migrate` and `protean db upgrade` on a database under [schema migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md). Do this before you deploy the subscriber, because the first message fails without the table.
1. Run [`protean idempotency cleanup`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md) on a schedule to delete old records.

Write any HTTP call and any command handler that the subscriber uses so that it can run twice. [Subscribers can skip a message that arrives twice](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/#repeated-messages) states what a rollback covers.

### Skip a repeated command

An idempotent subscriber cannot run a synchronous command that saves an event-sourced aggregate when the event store commits on its own connection, as Message DB does. `protean check` reports it as [`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write). Leave out `idempotent=True`, and pass an `idempotency_key` with the command:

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

Put the subscriber's name in the key. Two subscribers of one stream then use different keys. The key needs the Redis idempotency store, which [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/#idempotency) shows how to set up.

## Choose when messages are processed

In production, keep the default and run the server:

```
# domain.toml
message_processing = "async"
```

```
protean server
```

In development and tests, run each subscriber inside the call to `publish()`:

```
# domain.toml
message_processing = "sync"
```

Inside a Unit of Work, the subscribers run when it commits. [Processing modes](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/#processing-modes) states what happens when one of them raises.

[Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md) explains how the server reads from a broker.

## Handle an error

Define a `handle_error` class method. The server calls it with the exception and the payload:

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

Use `handle_error` to log the failure or to notify someone. [Custom error handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#custom-error-handling) states what happens to the message afterwards.

With `message_processing = "sync"`, Protean does not call `handle_error`. Catch the exception around `publish()`. When you publish inside a Unit of Work, catch it around the whole `with UnitOfWork()` block. [Processing modes](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/#processing-modes) states which exceptions leave the block.

## Read the message id

Read `g.message_in_context` to get the id and the stream of the message. Here the subscriber keeps its own list of the messages it processed:

```
import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import field
from protean.utils.globals import current_domain, g
from protean.utils.query import Q

logger = logging.getLogger(__name__)
class Shipment(Aggregate):
    order_id: str
    items: list[str] = field(default_factory=list)


class ProcessedMessage(Aggregate):
    message_id: str


class CreateShipment(Command, part_of=Shipment):
    order_id: str
    items: list[str] = field(default_factory=list)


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

The server sets this value. With `message_processing = "sync"`, Protean does not set it. The [`Subscriber` rules](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#subscriber) list its attributes.

A command that the subscriber sends with `domain.process()` takes this message id as its `causation_id`. [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#service-boundary-handling) shows how to trace a message across services.

## Put the steps together

Here two subscribers process messages from a payment gateway and a shipping provider:

```
import logging

from protean import Aggregate, Domain, Subscriber
from protean.fields import auto, field

logger = logging.getLogger(__name__)

domain = Domain()
domain.config["message_processing"] = "sync"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_email: str = field(max_length=255)
    total_amount: float
    status: str = field(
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
        print(f"Order created: {order.order_id} (status: {order.status})")

        # Simulate external payment gateway confirming payment
        domain.brokers["default"].publish(
            "payment_gateway",
            {
                "order_id": str(order.order_id),
                "status": "SUCCESS",
                "transaction_id": "txn-42",
            },
        )

        # Verify order is now paid
        updated = domain.repository_for(Order).get(order.order_id)
        print(f"After payment webhook: status={updated.status}")
        assert updated.status == "PAID"

        # Simulate external shipping provider sending an update
        domain.brokers["default"].publish(
            "shipping_updates",
            {"order_id": str(order.order_id), "tracking_number": "TRACK-12345"},
        )

        # Verify order is now shipped
        updated = domain.repository_for(Order).get(order.order_id)
        print(f"After shipping webhook: status={updated.status}")
        assert updated.status == "SHIPPED"

        print("\nAll webhooks processed successfully!")
```

1. `PaymentWebhookSubscriber` reads the `payment_gateway` stream.
1. `__call__` takes the order id and the status from the payload, and updates the order.
1. The server calls `handle_error` when `__call__` raises.
1. `ShippingUpdateSubscriber` reads its own stream, `shipping_updates`.

______________________________________________________________________

See also

**Concept overview:** [Subscribers](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md): Anti-corruption layer for external message consumption.

**Patterns:**

- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Patterns for integrating with external bounded contexts.
- [Connecting Concepts Across Domains](https://docs.proteanhq.com/dev/patterns/connect-concepts-across-domains/index.md): Bridging domain boundaries with shared concepts.
