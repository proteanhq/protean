# Publishing Events to External Brokers

## The Problem

Your bounded context raises domain events that drive internal reactions: event
handlers sync state across aggregates, projectors update read models, and
process managers coordinate workflows. All of these flow through a single
internal broker (typically Redis Streams via the outbox pattern).

But some events are part of your **public contract**. Other bounded contexts,
partner systems, or downstream services need to consume them. You mark events
with `published=True` to signal this intent:

```python
--8<-- "patterns/publishing-events-to-external-brokers/001/domain.py:published_event"
```

Without external dispatch, `published=True` is a semantic marker with no
runtime effect. The event only flows through the internal broker. External
consumers never see it.

You could work around this by writing an event handler that manually publishes
to a second broker:

```python
# fragment
# Anti-pattern: manual relay handler
class ExternalRelayHandler(EventHandler, part_of=Order):

    @handle(OrderShipped)
    def relay(self, event: OrderShipped):
        external_broker = current_domain.brokers["partner_kafka"]
        external_broker.publish(
            stream="orders",
            data=event.payload,
        )
```

This has several problems:

1. **Coupled to broker internals**: The handler bypasses Protean's outbox,
   losing transactional guarantees. If the relay handler succeeds but the
   internal side fails (or vice versa), you get split-brain.

2. **No independent retry**: A transient failure on the external broker
   fails the handler, which blocks internal processing.

3. **Metadata leaks**: The event's internal metadata (`expected_version`,
   `priority`, `asynchronous`) is irrelevant (and potentially confusing) to
   external consumers.

4. **Every published event needs a handler**: As the public surface grows,
   you accumulate boilerplate relay handlers.

---

## The Pattern

**Fork at the outbox.** When a `published=True` event is persisted, create
one outbox row per target broker, one for internal dispatch and one for each
configured external broker. Each row is processed independently by its own `OutboxProcessor`,
with independent retry, independent status tracking, and an external-specific
message envelope that strips internal metadata.

The producing bounded context's responsibility ends at broker push. It does
not track whether external consumers have read the message. The external broker
handles delivery semantics from that point.

### Core Principles

1. **Transactional atomicity**: On a database with transactions, internal and
   external outbox rows are written in one transaction, together with the
   change to a state-based aggregate. An event-sourced aggregate's events can
   be [stored before their outbox rows](../concepts/async-processing/outbox.md#the-event-store-is-the-durable-anchor).

2. **Independent failure isolation**: External broker downtime does not block
   internal event processing. Each outbox row advances through the lifecycle
   independently.

3. **Clean external envelope**: External consumers receive only the fields
   they need: headers for deduplication, domain context for routing, and
   user-provided extensions. Internal routing fields (`expected_version`,
   `asynchronous`, `priority`) are stripped.

4. **Zero-change backward compatibility**: The feature activates only when
   the outbox is on and `external_brokers` is explicitly configured. Existing
   deployments are unaffected.

---

## Applying the Pattern

[Dispatching Published Events to External Brokers](../guides/server/external-event-dispatch.md) gives the steps:

- **Events:** Mark the events of your public contract in
  [Mark events as published](../guides/server/external-event-dispatch.md#1-mark-events-as-published).
- **Configuration:** Name the brokers in
  [Configure the external broker](../guides/server/external-event-dispatch.md#2-configure-the-external-broker).
- **Server:** Run the outbox processors in
  [Start the server](../guides/server/external-event-dispatch.md#4-start-the-server).
- **Consumer:** Translate the event into a command in
  [Read the event in the consuming domain](../guides/server/external-event-dispatch.md#read-the-event-in-the-consuming-domain).
- **Several partners:** Send one event to more than one broker in
  [Multiple external brokers](../guides/server/external-event-dispatch.md#multiple-external-brokers).

---

## External Message Envelope

The guide shows [an external message](../guides/server/external-event-dispatch.md#what-the-external-consumer-receives).
The table lists the metadata fields that Protean keeps in that message, the fields it strips,
and the reason for each:

| Field | Kept | Stripped | Why |
|-------|------|---------|-----|
| `headers.id` | Yes | | Idempotency / deduplication key |
| `headers.type` | Yes | | Event type for routing |
| `headers.time` | Yes | | Event timestamp |
| `headers.stream` | Yes | | Origin stream |
| `headers.traceparent` | Yes | | Distributed tracing |
| `headers.idempotency_key` | Yes | | Command deduplication key, null on an event |
| `headers.deadline` | Yes | | Command expiry time, null on an event |
| `domain.fqn` | Yes | | Fully qualified event name |
| `domain.kind` | Yes | | MESSAGE / EVENT / COMMAND |
| `domain.version` | Yes | | Schema version |
| `domain.sequence_id` | Yes | | Event ordering |
| `domain.correlation_id` | Yes | | Correlation tracking |
| `domain.causation_id` | Yes | | Causal chain |
| `domain.origin_stream` | Yes | | Where the event originated |
| `domain.stream_category` | Yes | | Routing category |
| `domain.expected_version` | | Yes | Internal concurrency control |
| `domain.asynchronous` | | Yes | Internal processing flag |
| `domain.priority` | | Yes | Internal priority routing |
| `event_store.*` | | Yes | Internal store positions |
| `envelope.checksum` | | Yes | Internal integrity check |
| `extensions.*` | Yes | | User-provided enrichments |
| `envelope.specversion` | Yes (hardcoded `"1.0"`) | | Protocol version |

---

## Anti-Patterns

### Manual relay handlers

```python
# fragment
# Bad: bypasses outbox guarantees
class ManualRelay(EventHandler, part_of=Order):
    @handle(OrderShipped)
    def relay(self, event):
        external_broker.publish(...)  # No transactional guarantee
```

Use `external_brokers` configuration instead. The outbox handles
transactional guarantees, retries, and failure isolation automatically.

### Publishing all events externally

```python
# fragment
# Bad: every event is published
class OrderNoteAdded(Event, part_of=Order, published=True):
    ...  # Internal detail, not a contract
```

Be selective. Only mark events as `published` when they are part of your
bounded context's **public API**. Internal implementation details should not
leak to external consumers. Every published event is a contract you must
maintain.

### Relying on internal metadata in consumers

```python
# fragment
# Bad: consumer depends on internal fields
def __call__(self, payload: dict):
    priority = payload["metadata"]["domain"]["priority"]  # Stripped!
    if priority > 5:
        ...
```

External envelopes intentionally strip `priority`, `expected_version`, and
other internal fields. Design your public events to carry all the context
consumers need in the event `data` and `extensions`.

---

## When to Use

- **Cross-bounded-context communication**: Other domains need to react to your
  events.
- **Partner integrations**: External systems consume events from your message
  broker.
- **Event-driven data pipelines**: Analytics, reporting, or data lake ingestion
  from your event stream.
- **Gradual migration**: You're splitting a monolith and need to publish events
  from the first extracted service.

## When Not to Use

- **Single bounded context**: If all consumers are internal event handlers
  within the same domain, external dispatch adds unnecessary overhead.
- **Synchronous API responses**: If the consumer needs a synchronous response,
  use an API call, not event dispatch.
- **Shared database**: If two services share a database (not recommended in
  DDD, but sometimes pragmatic), you don't need broker-based event dispatch.

---

## Trade-offs

| Dimension | Impact |
|-----------|--------|
| **Storage** | One additional outbox row per external broker per published event. For N external brokers and M published events per transaction, this adds N×M rows. |
| **Latency** | External dispatch runs on the outbox tick interval (default 1 second), same as internal. No additional latency. |
| **Ordering** | Each broker's rows are claimed by priority first, then in write order within a priority, so one aggregate's events go out in commit order. A retried row, a second worker, or host clocks that disagree can still publish events out of that order. The exception is a category partitioned with [`sequential_by`](../reference/server/sequential-by.md#how-the-outbox-keeps-a-key-in-order): a later row of a key waits until the key's earlier rows on that broker have published, so a retry or a second worker cannot reorder them. Cross-broker ordering is not guaranteed. |
| **Exactly-once** | The outbox provides at-least-once delivery. External consumers should be idempotent (use `headers.id` for deduplication). |
| **Schema evolution** | Published events are contracts. Use [event versioning](event-versioning-and-evolution.md) to evolve them without breaking consumers. |

---

## Summary

| Aspect | Recommendation |
|--------|---------------|
| Mark public events | `class X(Event, part_of=Agg, published=True):` |
| Configure external brokers | `outbox.external_brokers = ["broker_name"]` |
| Message envelope | Internal fields stripped automatically |
| Failure isolation | External broker failure doesn't block internal processing |
| Consumer responsibility | Use subscribers as anti-corruption layers |
| Ordering | Preserved per-broker, not cross-broker |
| Delivery guarantee | At-least-once; consumers must be idempotent |

---

!!! tip "Related reading"

    - [Outbox Pattern](../concepts/async-processing/outbox.md): How the
      transactional outbox works
    - [Fact Events as Integration Contracts](fact-events-as-integration-contracts.md):
      Using fact events instead of delta events for external consumers
    - [Consuming Events from Other Domains](consuming-events-from-other-domains.md):
      The consumer side: subscribers as anti-corruption layers
    - [CloudEvents as a Boundary Contract](cloudevents-interoperability.md):
      Standardized envelope format for interoperability
    - [Idempotent Event Handlers](idempotent-event-handlers.md): Why external
      consumers must handle duplicates
    - [External Dispatch Guide](../guides/server/external-event-dispatch.md):
      Step-by-step setup instructions
