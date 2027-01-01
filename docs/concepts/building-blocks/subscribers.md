# Subscribers

Subscribers consume messages from external message brokers. Subscribers are the
entry point for data and signals from outside the bounded context. These
include events published by other services, webhook payloads relayed through a
message queue, and any external message that needs to trigger domain logic.

Where [event handlers](./event-handlers.md) react to events raised
*within* the domain, subscribers react to messages arriving *from outside*.
This distinction keeps internal event processing and external integration
cleanly separated.

## Facts

### Subscribers listen to external broker streams. { data-toc-label="External Messages" }

A subscriber is bound to a specific stream on a specific message broker. It
receives raw messages from that stream and is responsible for interpreting
them and translating them into domain operations.

### Subscribers are associated with a broker and a stream. { data-toc-label="Broker and Stream" }

Every subscriber declares which broker it connects to and which stream it
listens on. This explicit configuration makes the external dependency visible
and keeps the wiring declarative.

### Subscribers implement a call interface. { data-toc-label="Call Interface" }

Each subscriber defines a single processing method that receives the incoming
message payload. This keeps the contract simple: one subscriber, one stream,
one processing entry point.

### Subscribers act as an anti-corruption layer. { data-toc-label="Anti-corruption" }

External systems use their own schemas, naming conventions, and data formats.
The subscriber is the place to translate those external representations into
the domain's own language before triggering [commands](./commands.md) or
domain operations. This prevents external models from leaking into the core
domain.

### Subscribers can trigger domain operations. { data-toc-label="Trigger Domain Logic" }

After parsing and translating an external message, a subscriber typically
starts a domain operation: it submits a command, invokes an
[application service](./application-services.md), or loads and changes an
[aggregate](./aggregates.md) directly through its
[repository](./repositories.md).

### Subscribers process messages asynchronously by default. { #processing-modes data-toc-label="Processing Modes" }

With the default `message_processing = "async"`, the broker stores a message, and the
server delivers it to the subscriber later:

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

With `message_processing = "sync"`, the call to `publish()` runs each subscriber of the
stream before it returns. When one subscriber raises, the subscribers after it do not run,
and the exception reaches the code that called `publish()`.

Inside a Unit of Work, `publish()` only records the message, and the subscribers run when
the Unit of Work commits. The writes of the Unit of Work are already saved at that point.
An exception in a subscriber then reaches the code that commits in one of two forms:

- **Unchanged**: A `TransactionError`, an `ExpectedVersionError` or a `ConfigurationError`.
- **As the cause of a `TransactionError`**: Any other exception.

A Unit of Work can also hold a command that runs
[after the commit](../../guides/change-state/commands.md#synchronous-vs-asynchronous-processing).
When that command fails too, the code that commits gets a `TransactionError` for every type
of subscriber exception. Its cause is an `ExceptionGroup` that holds both failures.

### Subscribers can skip a message that arrives twice. { #repeated-messages data-toc-label="Repeated Messages" }

A broker can deliver the same message more than once. A subscriber with `idempotent=True`
runs in a Unit of Work, and Protean records the message id in the same transaction as the
subscriber's writes. When the message arrives again, Protean finds the record and skips
the subscriber. When the subscriber raises, its writes and the record roll back together,
so the next delivery runs it again. Two subscribers of one stream keep separate records.

The rollback covers the writes to the subscriber's `database`. It does not undo an HTTP
call, or a command that the event store saved on its own connection. Such work must be
safe to repeat.

Protean takes the id from the payload, because a broker can give a new delivery id to the
same message.

### Subscribers support error handling. { data-toc-label="Error Handling" }

Subscribers can define error-handling logic for when message processing fails.
This allows the system to log failures, route messages to a dead-letter queue,
or attempt retries without crashing the message consumer.

### Subscribers differ from event handlers. { data-toc-label="Not Event Handlers" }

Event handlers subscribe to domain event streams managed by the framework's
event store. Subscribers subscribe to external broker streams managed by
infrastructure outside the domain. The two elements serve different
integration boundaries and should not be confused.

---

## Next steps

For practical details on defining and using subscribers in Protean, see the guide:

- [Subscribers](../../guides/consume-state/subscribers.md): Define a subscriber, check its payload, skip repeated messages, and handle errors.

For design guidance:

- [Consuming Events from Other Domains](../../patterns/consuming-events-from-other-domains.md): Patterns for integrating with external bounded contexts.
