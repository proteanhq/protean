# Process Managers

CQRS ES

Some business processes span multiple aggregates and take multiple steps to complete, an order fulfillment flow that moves through payment, inventory reservation, and shipping, for example. Event handlers work for simple one-step reactions, but when you need to track where you are in a multi-step workflow and decide what to do next, you need a process manager.

Process managers coordinate multi-step business processes that span multiple aggregates. They react to domain events from different streams, maintain their own state, and issue commands to other aggregates to move the workflow to its next step.

## The Event Chain: How Steps Connect

A process manager chains steps together through commands and events. The mechanism is a **command-event loop**:

1. An event arrives at the PM from an aggregate's stream.
1. The PM handler processes the event and issues a command to another aggregate.
1. That aggregate's command handler processes the command and raises a new event.
1. The new event arrives at the PM (because the PM subscribes to that aggregate's stream).
1. The next PM handler runs, potentially issuing another command.
1. The cycle repeats until the PM reaches a terminal state.

Here is the full loop for a two-step order fulfillment (order → payment → shipping):

```
  Order aggregate                                  Payment aggregate
  ──────────────                                   ─────────────────
  raises OrderPlaced ──┐                     ┌──► processes RequestPayment
                       │                     │     raises PaymentConfirmed ──┐
                       ▼                     │                              │
              ┌────────────────────┐         │                              │
              │ OrderFulfillmentPM │         │                              │
              │                    │         │                              │
              │ on_order_placed()  │─────────┘                              │
              │   issues RequestPayment                                     │
              │                    │◄───────────────────────────────────────┘
              │ on_payment_confirmed()
              │   issues CreateShipment ─────────┐
              │                    │              │    Shipping aggregate
              │ on_shipment_delivered()◄──────┐   │    ─────────────────
              │   mark_as_complete()    │     │   └──► processes CreateShipment
              └────────────────────┘         │        raises ShipmentDelivered
                                             └────────────────────────┘
```

Each arrow crosses an aggregate boundary through the event store. The PM never calls aggregate methods directly. It issues commands, and the aggregates' command handlers decide how to execute them.

## Why `stream_categories` Must Match the Aggregates You Command

The PM issues commands to `Payment` and `Shipping` aggregates. Those aggregates' command handlers raise events on their own streams (`ecommerce::payment` and `ecommerce::shipping`). For the PM to see `PaymentConfirmed` and `ShipmentDelivered`, it must subscribe to those streams.

**Rule of thumb:** if a PM handler issues a command to aggregate X, the PM must include aggregate X's stream in its `stream_categories` (or `aggregates` list). Otherwise, the PM will never see the response event and the workflow will stall.

```
# fragment
# The PM issues commands to Order, Payment, and Shipping aggregates.
# Therefore, it subscribes to all three streams.
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    ...
```

## Defining a Process Manager

Process managers are declared as a subclass of `ProcessManager`. Each handler method uses the `@handle` decorator with additional parameters for lifecycle management and event correlation.

```
from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import Float, Identifier, String

domain = Domain(__file__, "ecommerce")


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Float(required=True)


class PaymentConfirmed(Event, part_of="Payment"):
    payment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    amount: Float(required=True)


class PaymentFailed(Event, part_of="Payment"):
    payment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    reason: String(required=True)


class ShipmentDelivered(Event, part_of="Shipping"):
    order_id: Identifier(required=True)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)
    status: String(default="new")


class Payment(Aggregate):
    order_id: Identifier(required=True)
    amount: Float(required=True)


class Shipping(Aggregate):
    order_id: Identifier(required=True)


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    order_id: Identifier()
    payment_id: Identifier()
    status: String(default="new")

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

1. `start=True` marks this handler as an entry point. It creates a new PM instance when the event arrives.
1. `correlate="order_id"` extracts `event.order_id` to identify which PM instance should handle each event.
1. `end=True` automatically marks the PM as complete after the handler runs.
1. `mark_as_complete()` explicitly marks the PM as complete from within a handler.

## Issuing Commands

Process managers advance a workflow by issuing commands to other aggregates:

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
from protean.fields import Float, Identifier, String

domain = Domain(__file__, "ecommerce")


class RequestPayment(Command, part_of="Payment"):
    order_id: Identifier(required=True)
    amount: Float(required=True)


class CancelOrder(Command, part_of="Order"):
    order_id: Identifier(required=True)


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Float(required=True)


class PaymentFailed(Event, part_of="Payment"):
    payment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    reason: String(required=True)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)


class Payment(Aggregate):
    order_id: Identifier(required=True)
    amount: Float(required=True)


class OrderPaymentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    order_id: Identifier()
    status: String(default="new")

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
            CancelOrder(order_id=self.order_id)
        )
```

1. The handler issues `RequestPayment` to the `Payment` aggregate. This command is processed by `Payment`'s command handler, which will raise either `PaymentConfirmed` or `PaymentFailed`. And the PM will see that response event because it subscribes to the `ecommerce::payment` stream.
1. On payment failure, the handler issues `CancelOrder` to compensate, and `end=True` marks the PM as complete.

If the handler fails after issuing a command, the PM's own state change rolls back. The memory store, Message-DB and a `sql` store on its own database write the command at once, outside the handler's Unit of Work, so the command survives while the PM's transition does not. A `sql` store that shares the `default` database holds the command until the commit, so the rollback discards it with the transition. Keep issued commands idempotent so re-issuing one is safe.

## Process Manager Workflow

This is what happens each time an event is delivered to a PM:

1. **Event arrives**: The event store delivers an event from a subscribed stream.
1. **Load instance**: The framework extracts the correlation value from the event and loads the PM instance by replaying its transition events from the PM's own stream.
1. **Run handler**: The matched handler method executes with the PM's current state available.
1. **Issue commands**: The handler can issue commands to drive other aggregates.
1. **Persist transition**: After the handler completes, the framework captures the PM's field state as a transition event and appends it to the PM's stream.

## Correlation

Correlation determines which PM instance handles each event. Every handler must declare a `correlate` parameter.

### String Correlation

The simplest form names the event field that holds the correlation value:

```
# fragment
@handle(OrderPlaced, start=True, correlate="order_id")
def on_order_placed(self, event: OrderPlaced) -> None:
    self.order_id = event.order_id
```

Here, `event.order_id` is extracted and used to find or create the PM instance.

### Dictionary Correlation

When the event carries the value under a different name than the PM field, use a dictionary:

```
# fragment
@handle(ExternalPaymentReceived, correlate={"order_id": "ext_order_ref"})
def on_payment_received(self, event: ExternalPaymentReceived) -> None:
    ...
```

This reads `event.ext_order_ref` and routes the event by that value. The framework reads only the dictionary's value. The key, `order_id`, records which PM field the value belongs to. Events are matched by value, so two handlers can name different event fields as long as those fields hold the same value.

## Lifecycle Management

### Starting a Process

At least one handler must be marked with `start=True`. When a start event arrives and no PM instance exists for that correlation value, a new instance is created. If a non-start event arrives with no existing PM, it is silently skipped.

### Completing a Process

There are two ways to mark a PM as complete:

**Using `end=True`**. The PM is automatically marked complete after the handler runs:

```
# fragment
@handle(PaymentFailed, correlate="order_id", end=True)
def on_payment_failed(self, event: PaymentFailed) -> None:
    self.status = "cancelled"
```

**Using `mark_as_complete()`**, call explicitly within a handler for conditional completion:

```
# fragment
@handle(ShipmentDelivered, correlate="order_id")
def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
    self.status = "completed"
    self.mark_as_complete()
```

`end=True` completes the PM after every normal return from the handler, including an early `return` from a guard. When a handler should complete the PM on some paths only, call `mark_as_complete()` on those paths and leave out `end=True`.

`protean check` reports a process manager with no `end=True` handler as `PROCESS_MANAGER_UNCLOSED`. It reads only the `end=True` flag, so a process manager that completes through `mark_as_complete()` alone is reported too. Mark at least one terminating handler `end=True`.

### Completed Process Managers Skip Events

Once a PM is marked complete, any subsequent events for that correlation value are silently skipped. No new transition is persisted and no handler runs.

## Configuration Options

The [`ProcessManager`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#process-manager) reference lists each class keyword it accepts. [Stream Sources](#stream-sources) covers `stream_categories` and `aggregates`. `subscription_type`, `subscription_profile` and `subscription_config` work as they do on [event handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#subscription-options).

### Stream Sources

- **`stream_categories`**: List of stream categories the PM subscribes to. Include every aggregate stream that the PM needs to see events from, both the stream that triggers the workflow and the streams of aggregates the PM issues commands to.

  ```
  # fragment
  class OrderFulfillmentPM(
      ProcessManager,
      stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
  ):
      ...
  ```

- **`aggregates`**: Alternative to `stream_categories`, specify aggregates and Protean infers the stream categories from their stream configurations.

  ```
  # fragment
  class OrderFulfillmentPM(ProcessManager, aggregates=[Order, Payment, Shipping]):
      ...
  ```

## Handling Events from Other Domains

Process managers often coordinate workflows that span multiple bounded contexts. For example, an order fulfillment PM reacts to events from the Billing and Inventory domains in addition to its own Order domain.

When multiple domains are **co-located in the same repository** and share the same event store, use `register_external_event()` to give the PM typed access to external events:

```
from protean.fields import Float, Identifier


# Define external event classes in YOUR domain (no imports from other packages)
class PaymentReceived(Event):
    payment_id = Identifier(required=True)
    order_id = Identifier(required=True)
    amount = Float()


class InventoryReserved(Event):
    order_id = Identifier(required=True)
    product_id = Identifier(required=True)


class InventoryUnavailable(Event):
    order_id = Identifier(required=True)
    product_id = Identifier(required=True)


# Register them with the type strings used by the publishing domains
domain.register_external_event(PaymentReceived, "Billing.PaymentReceived.v1")
domain.register_external_event(InventoryReserved, "Inventory.InventoryReserved.v1")
domain.register_external_event(
    InventoryUnavailable, "Inventory.InventoryUnavailable.v1"
)
```

Then reference these events in the PM's handlers and include the external streams in `stream_categories`:

```
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",  # Own domain
        "billing::payment",  # External domain
        "inventory::inventory_item",  # External domain
    ],
):
    order_id = Identifier()
    status = String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentReceived, correlate="order_id")
    def on_payment_received(self, event: PaymentReceived) -> None:
        if self.status != "awaiting_payment":
            return
        self.status = "awaiting_inventory"
        current_domain.process(ReserveInventory(order_id=self.order_id))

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

`on_inventory_reserved` completes the process only when the order is waiting for inventory, so it calls `mark_as_complete()` inside its guard. With `end=True` instead, an `InventoryReserved` that arrived before the payment would complete the process on the early return. `on_inventory_unavailable` ends the process whatever its state, so `end=True` fits it.

When domains are **distributed as independent services**, use subscribers instead. The subscriber acts as an anti-corruption layer, translating raw broker payloads into internal commands or events that your PM can react to. See [Multi-Domain Applications, Cross-domain communication](https://docs.proteanhq.com/dev/guides/multi-domain-applications/#cross-domain-communication) for guidance on choosing between `register_external_event()` and subscribers.

## Error Handling

Process managers can define a `handle_error` class method for custom error handling, following the same pattern as [event handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/#error-handling):

```
# fragment
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    ...

    @classmethod
    def handle_error(cls, exc: Exception, message):
        logger.error(f"PM failed to process {message.type}: {exc}")
```

## Transition Events

After each handler runs, Protean auto-generates a transition event that captures:

- **`state`**: A dictionary snapshot of all PM field values
- **`handler_name`**: The name of the handler method that ran
- **`is_complete`**: Whether the PM is marked complete

These transition events are stored in the PM's own stream (`<pm_stream_category>-<correlation_value>`) and are used to reconstitute the PM's state when loading.

______________________________________________________________________

See also

**Concept overview:** [Process Managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md): Why process managers exist, when to use them vs. event handlers, and how the event chain works.

**Patterns:**

- [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md): Building resilient process managers with idempotency, compensation, and timeout handling.

**Related guide:** [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): The IDs that thread through process manager workflows, plus the programmatic causation chain API.
