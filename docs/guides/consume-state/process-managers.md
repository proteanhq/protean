# Process Managers

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to write the class that coordinates a process with several steps across
aggregates, such as an order that moves from payment to shipping. To learn how a process
manager connects the steps, and when an event handler is enough, see
[Process Managers](../../concepts/building-blocks/process-managers.md).

## Define a process manager {#defining-a-process-manager}

Subclass `ProcessManager`, and add the fields that record the progress of the process.
Write one method for each event, and decorate it with `@handle`:

```python hl_lines="51 56 61 65"
--8<-- "guides/consume-state/process-managers/001/domain.py:full"
```

1. `start=True` creates an instance when the event arrives and no instance exists for
   that order.

2. `correlate="order_id"` finds the instance by the value of `event.order_id`.

3. `end=True` completes the process after the method returns.

4. `mark_as_complete()` completes the process from inside the method.

The [`ProcessManager` reference][protean.ProcessManager] lists every class keyword. The
[`handle` reference][protean.handle] lists what the decorator accepts.
`subscription_type`, `subscription_profile` and `subscription_config` work as they do on
[event handlers](./event-handlers.md#subscription-options).

## Subscribe to every stream you command

List the stream of each aggregate in `stream_categories`. Include the aggregate that
starts the process, and every aggregate that receives a command from the process manager:

```python
# fragment
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    ...
```

A process manager that issues a command to `Payment` needs the `ecommerce::payment`
stream, because `Payment` raises `PaymentConfirmed` there. Without that stream, the
process stops at the payment step.

To name the aggregates instead, set `aggregates`. Protean takes the stream category of
each one:

```python
# fragment
class OrderFulfillmentPM(ProcessManager, aggregates=[Order, Payment, Shipping]):
    ...
```

## Issue a command

Call `current_domain.process()` in a handler method to start the next step:

```python
--8<-- "guides/consume-state/process-managers/003/domain.py:full"
```

1. The command handler of `Payment` handles `RequestPayment`. The `Payment` aggregate
   raises `PaymentConfirmed` or `PaymentFailed`, and the process manager reads the event
   from the `ecommerce::payment` stream.

2. When the payment fails, the process manager cancels the order. `end=True` then
   completes the process.

Write the command handler so that it can receive the same command twice. When a method of
the process manager fails after it issued a command,
[the command can survive the rollback](../../concepts/building-blocks/process-managers.md#process-managers-run-within-a-unit-of-work).
[Command Idempotency](../../patterns/command-idempotency.md) shows how to handle a
repeated command.

## Match an event to its process {#correlation}

Pass `correlate` to every `@handle`, with the name of the event field that identifies the
process:

```python
# fragment
@handle(OrderPlaced, start=True, correlate="order_id")
def on_order_placed(self, event: OrderPlaced) -> None:
    self.order_id = event.order_id
```

When an event holds the value under another name, pass a dictionary. The key is the field
of the process manager, and the value is the field of the event:

```python
# fragment
@handle(ExternalPaymentReceived, correlate={"order_id": "ext_order_ref"})
def on_payment_received(self, event: ExternalPaymentReceived) -> None:
    ...
```

Protean reads only the value, `ext_order_ref`. It does not set `order_id` for you, so
assign the field in the start handler.

## Start the process

Mark at least one handler with `start=True`. An event that arrives before the process
starts is skipped, so mark each event that can come first.

## Complete the process

Pass `end=True` when the process is over after every run of the method:

```python
# fragment
@handle(PaymentFailed, correlate="order_id", end=True)
def on_payment_failed(self, event: PaymentFailed) -> None:
    self.status = "cancelled"
```

`end=True` also completes the process when the method returns early. To complete it on
some paths only, leave out `end=True` and call `mark_as_complete()` on those paths:

```python
# fragment
@handle(ShipmentDelivered, correlate="order_id")
def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
    self.status = "completed"
    self.mark_as_complete()
```

Mark at least one handler with `end=True`. `protean check` reports a process manager
without one as `PROCESS_MANAGER_UNCLOSED`, and it does not count calls to
`mark_as_complete()`.

## Handle events from another domain {#handling-events-from-other-domains}

When the other domain is in the same repository and shares the event store, define an
event class for its event. Register the class with the event's type string:

```python
--8<-- "guides/consume-state/process-managers/004/domain.py:external_events"
```

Handle the class in the process manager, and add the other domain's stream to
`stream_categories`:

```python
--8<-- "guides/consume-state/process-managers/004/domain.py:process_manager"
```

`on_inventory_reserved` calls `mark_as_complete()` inside its check, because the event can
arrive before the payment. With `end=True`, that early event would complete the process.

When the other domain runs as a separate service, write a [subscriber](./subscribers.md)
that turns its messages into commands of your domain.
[Cross-domain communication](../multi-domain-applications.md#cross-domain-communication)
helps you choose between the two.

## Handle an error {#error-handling}

Define a `handle_error` class method. The server calls it with the exception and the
message:

```python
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

[Custom error handling](../server/error-handling.md#custom-error-handling) states what
happens to the message afterwards.

---

!!! seealso "See also"
    **Concept overview:** [Process Managers](../../concepts/building-blocks/process-managers.md): Why process managers exist, when to use them vs. event handlers, and how the event chain works.

    **Patterns:**

    - [Coordinating Long-Running Processes](../../patterns/coordinating-long-running-processes.md): Building resilient process managers with idempotency, compensation, and timeout handling.

    **Related guide:** [Correlation and Causation IDs](../observability/correlation-and-causation.md): The IDs that thread through process manager workflows, plus the programmatic causation chain API.
