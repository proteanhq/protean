# Process Managers

CQRS ES

Here is how to write the class that coordinates a process with several steps across aggregates, such as an order that moves from payment to shipping. To learn how a process manager connects the steps, and when an event handler is enough, see [Process Managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md).

## Define a process manager

Subclass `ProcessManager`, and add the fields that record the progress of the process. Write one method for each event, and decorate it with `@handle`:

```
from protean import Aggregate, Domain, Event, ProcessManager, handle

domain = Domain(__file__, "ecommerce")


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: float


class PaymentConfirmed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    amount: float


class PaymentFailed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    reason: str


class ShipmentDelivered(Event, part_of="Shipping"):
    order_id: str


class Order(Aggregate):
    customer_id: str
    total: float
    status: str = "new"


class Payment(Aggregate):
    order_id: str
    amount: float


class Shipping(Aggregate):
    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    order_id: str | None = None
    payment_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")  # (1) (2)
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.payment_id = event.payment_id
        self.status = "awaiting_shipment"

    @handle(PaymentFailed, correlate="order_id", end=True)  # (3)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"

    @handle(ShipmentDelivered, correlate="order_id")
    def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
        self.status = "completed"
        self.mark_as_complete()  # (4)
```

1. `start=True` creates an instance when the event arrives and no instance exists for that order.
1. `correlate="order_id"` finds the instance by the value of `event.order_id`.
1. `end=True` completes the process after the method returns.
1. `mark_as_complete()` completes the process from inside the method.

The ProcessManager reference lists every class keyword. The handle reference lists what the decorator accepts. `subscription_type`, `subscription_profile` and `subscription_config` work as they do on [event handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#subscription-options).

## Subscribe to every stream you command

List the stream of each aggregate in `stream_categories`. Include the aggregate that starts the process, and every aggregate that receives a command from the process manager:

```
# fragment
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    ...
```

A process manager that issues a command to `Payment` needs the `ecommerce::payment` stream, because `Payment` raises `PaymentConfirmed` there. Without that stream, the process stops at the payment step.

To name the aggregates instead, set `aggregates`. Protean takes the stream category of each one:

```
# fragment
class OrderFulfillmentPM(ProcessManager, aggregates=[Order, Payment, Shipping]):
    ...
```

## Issue a command

Call `current_domain.process()` in a handler method to start the next step:

```
from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    ProcessManager,
    current_domain,
    handle,
)

domain = Domain(__file__, "ecommerce")


class RequestPayment(Command, part_of="Payment"):
    order_id: str
    amount: float


class CancelOrder(Command, part_of="Order"):
    order_id: str


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: float


class PaymentFailed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    reason: str


class Order(Aggregate):
    customer_id: str
    total: float


class Payment(Aggregate):
    order_id: str
    amount: float


class OrderPaymentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"
        current_domain.process(  # (1)
            RequestPayment(order_id=event.order_id, amount=event.total)
        )

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"
        current_domain.process(  # (2)
            CancelOrder(order_id=event.order_id)
        )
```

1. The command handler of `Payment` handles `RequestPayment`. The `Payment` aggregate raises `PaymentConfirmed` or `PaymentFailed`, and the process manager reads the event from the `ecommerce::payment` stream.
1. When the payment fails, the process manager cancels the order. `end=True` then completes the process.

Write the command handler so that it can receive the same command twice. When a method of the process manager fails after it issued a command, [the command can survive the rollback](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/#process-managers-run-within-a-unit-of-work). [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md) shows how to handle a repeated command.

## Match an event to its process

Pass `correlate` to every `@handle`, with the name of the event field that identifies the process:

```
# fragment
@handle(OrderPlaced, start=True, correlate="order_id")
def on_order_placed(self, event: OrderPlaced) -> None:
    self.order_id = event.order_id
```

When an event holds the value under another name, pass a dictionary. The key is the field of the process manager, and the value is the field of the event:

```
# fragment
@handle(ExternalPaymentReceived, correlate={"order_id": "ext_order_ref"})
def on_payment_received(self, event: ExternalPaymentReceived) -> None:
    ...
```

Protean reads only the value, `ext_order_ref`. It does not set `order_id` for you, so assign the field in the start handler.

## Start the process

Mark at least one handler with `start=True`. An event that arrives before the process starts is skipped, so mark each event that can come first.

## Complete the process

Pass `end=True` when the process is over after every run of the method:

```
# fragment
@handle(PaymentFailed, correlate="order_id", end=True)
def on_payment_failed(self, event: PaymentFailed) -> None:
    self.status = "cancelled"
```

`end=True` also completes the process when the method returns early. To complete it on some paths only, leave out `end=True` and call `mark_as_complete()` on those paths:

```
# fragment
@handle(ShipmentDelivered, correlate="order_id")
def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
    self.status = "completed"
    self.mark_as_complete()
```

Mark at least one handler with `end=True`. `protean check` reports a process manager without one as `PROCESS_MANAGER_UNCLOSED`, and it does not count calls to `mark_as_complete()`.

## Handle events from another domain

When the other domain is in the same repository and shares the event store, define an event class for its event. Register the class with the event's type string:

```
# Define external event classes in YOUR domain (no imports from other packages)
class PaymentReceived(Event):
    payment_id: str
    order_id: str
    amount: float | None = None


class InventoryReserved(Event):
    order_id: str
    product_id: str


class InventoryUnavailable(Event):
    order_id: str
    product_id: str


# Register them with the type strings used by the publishing domains
domain.register_external_event(PaymentReceived, "Billing.PaymentReceived.v1")
domain.register_external_event(InventoryReserved, "Inventory.InventoryReserved.v1")
domain.register_external_event(
    InventoryUnavailable, "Inventory.InventoryUnavailable.v1"
)
```

Handle the class in the process manager, and add the other domain's stream to `stream_categories`:

```
class ReserveInventory(Command, part_of="Order"):
    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",  # Own domain
        "billing::payment",  # External domain
        "inventory::inventory_item",  # External domain
    ],
):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentReceived, correlate="order_id")
    def on_payment_received(self, event: PaymentReceived) -> None:
        if self.status != "awaiting_payment":
            return
        self.status = "awaiting_inventory"
        current_domain.process(ReserveInventory(order_id=event.order_id))

    @handle(InventoryReserved, correlate="order_id")
    def on_inventory_reserved(self, event: InventoryReserved) -> None:
        if self.status != "awaiting_inventory":
            return
        self.status = "completed"
        self.mark_as_complete()

    @handle(InventoryUnavailable, correlate="order_id", end=True)
    def on_inventory_unavailable(self, event: InventoryUnavailable) -> None:
        self.status = "inventory_unavailable"
```

`on_inventory_reserved` calls `mark_as_complete()` inside its check, because the event can arrive before the payment. With `end=True`, that early event would complete the process.

When the other domain runs as a separate service, write a [subscriber](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md) that turns its messages into commands of your domain. [Cross-domain communication](https://docs.proteanhq.com/dev/guides/multi-domain-applications/#cross-domain-communication) helps you choose between the two.

## Handle an error

Define a `handle_error` class method. The server calls it with the exception and the message:

```
# fragment
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    ...

    @classmethod
    def handle_error(cls, exc: Exception, message):
        logger.error(f"PM failed to process {message.metadata.headers.type}: {exc}")
```

[Custom error handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#custom-error-handling) states what happens to the message afterwards.

______________________________________________________________________

See also

**Concept overview:** [Process Managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md): Why process managers exist, when to use them vs. event handlers, and how the event chain works.

**Patterns:**

- [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md): Building resilient process managers with idempotency, compensation, and timeout handling.

**Related guide:** [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): The IDs that thread through process manager workflows, plus the programmatic causation chain API.
