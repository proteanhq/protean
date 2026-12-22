# Subscribers

Subscribers consume messages from external message brokers. Subscribers are the entry point for data and signals from outside the bounded context. These include events published by other services, webhook payloads relayed through a message queue, and any external message that needs to trigger domain logic.

Where [event handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md) react to events raised *within* the domain, subscribers react to messages arriving *from outside*. This distinction keeps internal event processing and external integration cleanly separated.

## Facts

### Subscribers listen to external broker streams.

A subscriber is bound to a specific stream on a specific message broker. It receives raw messages from that stream and is responsible for interpreting them and translating them into domain operations.

### Subscribers are associated with a broker and a stream.

Every subscriber declares which broker it connects to and which stream it listens on. This explicit configuration makes the external dependency visible and keeps the wiring declarative.

### Subscribers implement a call interface.

Each subscriber defines a single processing method that receives the incoming message payload. This keeps the contract simple: one subscriber, one stream, one processing entry point.

### Subscribers act as an anti-corruption layer.

External systems use their own schemas, naming conventions, and data formats. The subscriber is the place to translate those external representations into the domain's own language before triggering [commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md) or domain operations. This prevents external models from leaking into the core domain.

### Subscribers can trigger domain operations.

After parsing and translating an external message, a subscriber typically starts a domain operation: it submits a command, invokes an [application service](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md), or loads and changes an [aggregate](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) directly through its [repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md).

### Subscribers support error handling.

Subscribers can define error-handling logic for when message processing fails. This allows the system to log failures, route messages to a dead-letter queue, or attempt retries without crashing the message consumer.

### Subscribers differ from event handlers.

Event handlers subscribe to domain event streams managed by the framework's event store. Subscribers subscribe to external broker streams managed by infrastructure outside the domain. The two elements serve different integration boundaries and should not be confused.

______________________________________________________________________

## Next steps

For practical details on defining and using subscribers in Protean, see the guide:

- [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md): Defining subscribers, configuration, processing modes, and error handling.

For design guidance:

- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Patterns for integrating with external bounded contexts.
