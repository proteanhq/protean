# Subscribers

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Subscribers consume messages from external message brokers and other systems
outside the domain boundary. They bridge external messaging infrastructure and
the domain's internal handling, serving as the entry point for inter-system
integration at the messaging level.

!!!note "Subscribers vs. Event Handlers"
    **Event handlers** consume domain events from the internal event store and
    are associated with an aggregate via `part_of`. Use them to react to changes
    within your bounded context.

    **Subscribers** consume raw `dict` payloads from external brokers and are
    associated with a `stream`. Use them to consume messages from external
    systems like payment gateways, shipping providers, or third-party webhooks.

    See [Event Handlers](event-handlers.md) for handling domain events.

For background on how subscribers bridge external systems, see
[Subscribers concept](../../concepts/building-blocks/subscribers.md).

## Defining a Subscriber

Subscribers are defined with the `Domain.subscriber` decorator:

```python hl_lines="21-30"
--8<-- "guides/consume-state/003/domain.py:full"
```

1. The `Subscriber` base class with `stream="payment_gateway"` declares a
   subscriber that listens to the `"payment_gateway"` broker stream. The default
   broker is used since no `broker` parameter is specified.

2. The `__call__` method receives a raw `dict` payload. The structure of the
   payload depends entirely on what the external system publishes.

3. The subscriber loads the relevant aggregate from the repository, applies
   business logic, and persists the changes.

## Subscriber Workflow

```mermaid
sequenceDiagram
  autonumber
  External System->>Broker: Publish Message
  Broker->>Broker: Store in Stream

  Note over Broker,Subscriber: Asynchronous Processing (Engine)

  Broker->>Engine: Deliver Message Batch
  Engine->>Subscriber: __call__(payload)
  Subscriber->>Subscriber: Process Message
  Subscriber->>Repository: Load/Update Aggregate
  Repository-->>Subscriber: Done
  Subscriber->>Repository: Persist Changes
  Subscriber-->>Engine: Success/Failure
  Engine->>Broker: Acknowledge / Nack
```

1. **External System Publishes Message**: An external system sends a message to
   the broker on a named stream.

1. **Broker Stores Message**: The broker stores the message in the stream for
   later consumption.

1. **Engine Delivers Messages**: The Protean Engine's broker subscription polls
   the broker for new messages in batches.

1. **Engine Invokes Subscriber**: For each message, the engine instantiates the
   subscriber and calls its `__call__` method with the raw `dict` payload.

1. **Subscriber Processes Message**: The subscriber extracts data from the
   payload and performs business logic.

1. **Load/Update Aggregate**: The subscriber may load and modify aggregates
   through repositories.

1. **Persist Changes**: Modified aggregates are persisted.

1. **Acknowledge/Nack**: On success, the message is acknowledged. On failure,
   it is negatively acknowledged for potential reprocessing.

## Configuration Options

The [`BaseSubscriber`][protean.core.subscriber.BaseSubscriber] reference lists
each option the decorator accepts.

### `stream` (required)

The name of the broker stream this subscriber listens to. This must be
specified; omitting it raises an `IncorrectUsageError`.

```python
# fragment
--8<-- "guides/consume-state/subscribers/001/domain.py:stream"
```

### `broker` (optional, default: `"default"`)

The name of the broker to use, as configured in the domain configuration. If
not specified, the subscriber uses the `"default"` broker. The domain below
configures an `analytics` broker next to the default one:

```python
--8<-- "guides/consume-state/subscribers/001/domain.py:config"
--8<-- "guides/consume-state/subscribers/001/domain.py:broker"
```

!!!note
    The broker name must correspond to a broker configured in your domain
    configuration. If the specified broker has not been configured, Protean
    will raise a `ConfigurationError` during domain initialization.

    See [Brokers](../../reference/adapters/broker/index.md) for details on configuring
    brokers.

### `idempotent` (optional, default: `False`)

A broker can deliver the same message more than once. With `idempotent=True`,
Protean skips a message the subscriber has already processed:

```python
--8<-- "guides/consume-state/subscribers/005/domain.py:subscriber"
```

Protean reads the message id from the payload at `metadata.headers.id`, which
every event Protean publishes to a broker carries. It runs `__call__` inside a unit of
work and, in the same unit of work, records a marker for the pair of that id
and the subscriber's fully-qualified class name. When the same payload arrives
again, Protean finds the marker and skips `__call__`. When `__call__` raises,
its writes and the marker roll back together, so the next delivery runs it
again. Two subscribers on the same stream keep separate markers.

The rollback covers writes made through repositories on the subscriber's
`database`. It does not cover a command the subscriber issues with
`domain.process` on an event store that writes outside the unit of work, such
as Message DB: that call stores the command in the event store at once, and the
store keeps it after a rollback. A redelivery after a raise then issues the
command again. A `sql` event store that shares the `default` database holds
the command until the unit of work commits, so a rollback discards it.
It also does not cover side effects outside the database, such as an HTTP call.
Write the handlers of such commands, and any such side effects, so that they are
safe to repeat.

An idempotent subscriber cannot process a command synchronously when that
command saves an event-sourced aggregate on such an event store. The marker
is a database write, and the event store commits the command's events on its
own connection. The commit raises `IncorrectUsageError` before it stores
the aggregate's events. The event store already holds the command by then.
`protean check` reports such a subscriber as
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](../../reference/fitness-functions.md#es-append-mixed-with-database-write).
Drop `idempotent=True` and pass the subscriber's name and the message id as
the command's `idempotency_key`. Protean then skips a command it has already
processed. The key is global, so the name keeps two subscribers of one stream
from sharing it:

```python
# fragment
@domain.subscriber(stream="payments")
class PaymentSubscriber:
    def __call__(self, payload: dict) -> None:
        message_id = payload["metadata"]["headers"]["id"]
        current_domain.process(
            Deposit(account_id=payload["account_id"], amount=payload["amount"]),
            idempotency_key=f"PaymentSubscriber:{message_id}",
        )
```

The `idempotency_key` needs the Redis idempotency store. See
[Commands](../change-state/commands.md).

An idempotent subscriber runs inside a unit of work, so `broker.publish` does
not send the message at once. Protean stores each message the subscriber
publishes on its marker, in the same transaction, and sends the message after
the commit. A second write then clears the stored messages. A send can fail, or
the process can stop before the send. The next delivery then sends the stored
messages and skips `__call__`. Delivery of these messages is at least once.
The next delivery sends a message again when the process stops after the send
and before the clear, or when the clear fails. It also sends a message again
when a later send of the same commit fails. The stored messages
go out only on a redelivery, and
[Exactly-once effect](../../reference/guarantees.md#exactly-once-effect) lists
the cases that end the redeliveries.

The broker's own delivery id is never used as the key, because a redelivery
can carry a new one. A payload whose `metadata.headers.id` is missing, blank,
not a string, or longer than 255 characters is an error for an idempotent
subscriber: Protean logs it, does not call
`__call__`, and treats the message as failed. The Engine passes the
`InsufficientDataError` to `handle_error`. In synchronous mode, `publish`
raises it.

Protean registers the marker table only when a projector or subscriber sets
`idempotent=True`. Run `protean db setup` to create it before you deploy, or on
a database under [schema migrations](../compose-a-domain/schema-migrations.md)
run `protean db migrate` and `protean db upgrade`. Without the table, the first
delivery fails when it queries the missing table. `protean idempotency cleanup` removes old markers, as it does for
projectors.

On the in-memory provider, Protean skips a message whose marker it finds, but
it does not stop two concurrent deliveries from both running. A relational
provider adds a unique index that stops the second one. See
[ADR-0017](../../adr/0017-consume-side-idempotency-for-projectors.md).

### `database` (optional, default: `"default"`)

The database provider that stores the markers of an `idempotent` subscriber.
Use the provider the subscriber writes to, so that the marker and the writes
commit in the same transaction. `domain.init()` raises a `ConfigurationError`
when an idempotent subscriber names a provider that is not configured, or one
with `managed = false`, which has no marker table. Protean ignores this option
when `idempotent` is `False`.

## Processing Modes

### Synchronous Processing

When `message_processing` is set to `"sync"`, subscribers are invoked
immediately within the `publish()` call. This is useful for development,
testing, and simple applications.

```toml
# domain.toml
message_processing = "sync"
```

In sync mode, when a message is published to a broker stream, the broker looks
up all subscribers registered for that stream and invokes them inline before
returning.

### Asynchronous Processing

When `message_processing` is set to `"async"` (the default), messages are
stored in the broker and processed later by the Protean Engine. This is the
recommended mode for production.

```toml
# domain.toml
message_processing = "async"
```

In async mode, you must run the Protean server to process subscriber messages:

```bash
protean server
```

The engine creates a broker subscription for each registered subscriber,
managing consumer groups, message batching, and acknowledgment automatically.

Learn more in [Server](../../concepts/async-processing/index.md) and
[Subscriptions](../../concepts/async-processing/subscriptions.md).

## Error Handling

Subscribers support custom error handling through the optional `handle_error`
method. This method is called when an exception occurs during message
processing, allowing you to implement specialized error handling strategies.

### The `handle_error` Method

You can define a `handle_error` class method in your subscriber to handle
exceptions:

```python
--8<-- "guides/consume-state/subscribers/002/domain.py:handle-error"
```

### How It Works

1. When an exception occurs in a subscriber's `__call__` method, the Protean
   Engine catches it.
2. The engine logs detailed error information including stack traces.
3. The engine calls the subscriber's `handle_error` classmethod, passing:
   - The original exception that was raised
   - The message `dict` being processed when the exception occurred
4. After `handle_error` completes, processing continues with the next message.
5. The failed message is negatively acknowledged for potential reprocessing by
   the broker.

### Error Handler Failures

If an exception occurs within the `handle_error` method itself, the Protean
Engine will catch and log that exception as well, so the message processing
pipeline continues to function. This provides an additional layer
of resilience:

```python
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
2. Use error handlers for logging, notification, and simple recovery.
3. Do not throw exceptions from error handlers unless absolutely necessary.
4. Consider implementing retry logic or dead-letter patterns for persistent
   failures.

## Patterns

### Payload Validation

Subscribers receive raw dicts from external systems. Validate shape and types
before trusting the data. In Python, `bool` is a subclass of `int`, so a check
for a number must turn away `True` and `False` first:

```python
--8<-- "guides/consume-state/subscribers/003/domain.py:subscriber"
```

### Accessing Message Context

The Protean Engine sets `g.message_in_context` during subscriber processing,
using the same mechanism as event and command handlers. This gives subscribers
access to the message ID and stream name, useful for idempotency checks,
audit logging, and debugging:

```python
--8<-- "guides/consume-state/subscribers/004/domain.py:imports"
--8<-- "guides/consume-state/subscribers/004/domain.py:subscriber"
```

The context `Message` wraps the broker metadata:

| Attribute | Description |
|-----------|-------------|
| `msg.metadata.headers.id` | The message identifier: the source message's ID when the payload carries one at `metadata.headers.id` (as messages Protean publishes do), otherwise the broker-assigned ID |
| `msg.metadata.headers.stream` | The broker stream from which the message was consumed |
| `msg.data` | The raw payload `dict` |

Because this is the same `message_in_context` used for domain events and
commands, any command the subscriber dispatches via `domain.process()`
automatically inherits this message ID as its `causation_id`. That
`causation_id` links the full trace chain back to the original external
message. Protean also preserves the `correlation_id` from the source service
automatically, so the causal chain stays connected across service boundaries.

The context is automatically set before `__call__` is invoked and cleaned up
afterward, even if the subscriber raises an exception.

For a complete guide on how correlation and causation IDs flow across service
boundaries, see
[Correlation and Causation IDs](../observability/correlation-and-causation.md#service-boundary-handling).

## Subscribers vs. Event Handlers

| Aspect | Event Handler | Subscriber |
|--------|--------------|------------|
| **Decorator** | `@domain.event_handler` | `@domain.subscriber` |
| **Message source** | Internal event store | External message broker |
| **Association** | `part_of` an aggregate | `stream` on a broker |
| **Payload type** | Typed domain event objects | Raw `dict` payloads |
| **Dispatch** | `@handle(EventClass)` per event type | Single `__call__(payload)` for all messages |
| **Processing config** | `event_processing` | `message_processing` |
| **Use case** | React to domain changes within bounded context | Consume messages from external systems |

Use **event handlers** when you need to react to events raised by aggregates
within your domain. Use **subscribers** when you need to integrate with external
systems that publish messages to a broker.

## Complete Example

Below is a comprehensive example showing two subscribers processing webhooks
from different external systems, a payment gateway and a shipping provider:

```python hl_lines="23-46 49-62"
--8<-- "guides/consume-state/004/domain.py:full"
```

1. `PaymentWebhookSubscriber` listens to the `"payment_gateway"` stream on the
   default broker.

2. The `__call__` method receives the raw webhook payload, extracts the order
   ID and status, and updates the order accordingly.

3. The `handle_error` classmethod provides custom error handling. If `__call__`
   raises an exception, this method is invoked with the exception and the
   original message.

4. `ShippingUpdateSubscriber` listens to a different stream
   (`"shipping_updates"`), demonstrating that multiple subscribers can coexist,
   each consuming from their own stream.

---

!!! seealso "See also"
    **Concept overview:** [Subscribers](../../concepts/building-blocks/subscribers.md): Anti-corruption layer for external message consumption.

    **Patterns:**

    - [Consuming Events from Other Domains](../../patterns/consuming-events-from-other-domains.md): Patterns for integrating with external bounded contexts.
    - [Connecting Concepts Across Domains](../../patterns/connect-concepts-across-domains.md): Bridging domain boundaries with shared concepts.
