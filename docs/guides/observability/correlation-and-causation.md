# Correlation and causation IDs

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Every command and event in Protean carries two tracing identifiers
(`correlation_id` and `causation_id`) that let you reconstruct the full causal
history of any business operation.

## The out-of-the-box guarantee

Protean generates and propagates correlation and causation IDs automatically.
No opt-in configuration, no manual wiring. The moment you call
`domain.process()`, every command and event in the resulting chain carries
both IDs:

- **`correlation_id`**: A constant identifier shared by *every* message in
  the chain. It answers: "Which business operation does this message belong to?"
- **`causation_id`**: The `headers.id` of the *immediate parent* message.
  It answers: "What directly caused this message?"

Take a small order domain. The command handler for `PlaceOrder` raises
`OrderPlaced`. An event handler reacts to `OrderPlaced` by dispatching
`ConfirmOrder`:

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:model"
```

Placing an order takes one call:

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:process"
```

When no external `correlation_id` is provided, Protean generates a UUID4 hex
string (32 characters, no dashes). Every downstream event and command inherits
it. You never need to check for `None`.

---

## Passing correlation IDs from external callers

In production, the `correlation_id` typically originates outside Protean, from an API
gateway, frontend client, or upstream service. There are two ways to pass it
in.

### Explicitly via `domain.process()`

Pass the `correlation_id` parameter directly:

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:explicit"
```

### Automatically via HTTP headers

When using the `DomainContextMiddleware` with FastAPI, the middleware
extracts `X-Correlation-ID` (falling back to `X-Request-ID`) from the
incoming request and stores it in the global context.
`current_domain.process()` reads the ID from the global context automatically:

```python
--8<-- "guides/observability/correlation-and-causation/002/domain.py:imports"
--8<-- "guides/observability/correlation-and-causation/002/domain.py:middleware"
```

The middleware also injects `X-Correlation-ID` into the response, reflecting
the ID that was actually used (from header, explicit param, or auto-generated).

### Error responses include correlation ID

When `register_exception_handlers` is used alongside `DomainContextMiddleware`,
error responses automatically include `correlation_id` in the JSON body.
API consumers can correlate errors with the originating request without
inspecting response headers:

```json
{
  "error": "Order not found",
  "correlation_id": "ext-123"
}
```

This works for all Protean exception types (`ValidationError`,
`ObjectNotFoundError`, `InvalidStateError`, `InvalidOperationError`,
`InvalidDataError`, and plain `ValueError`). The body `correlation_id`
matches the `X-Correlation-ID` response header. Routes outside a domain
context do not include the field.

### Priority of correlation ID sources

When multiple sources provide a correlation ID, Protean resolves them in
this order:

1. **Explicit `correlation_id` parameter** on `domain.process()`, highest priority
2. **Parent message context** (`g.message_in_context`), used when an event handler dispatches a
   new command
3. **HTTP request header** (`g.request_correlation_id`), set by `DomainContextMiddleware`
4. **Auto-generated UUID4 hex**: Fallback when none of the above is present

---

## Full propagation flow

The following diagram shows how `correlation_id` and `causation_id` flow
through a typical command-event chain, starting from an HTTP request:

```mermaid
sequenceDiagram
    participant Client
    participant Middleware as DomainContext<br/>Middleware
    participant CP as Command<br/>Processor
    participant CH as Command<br/>Handler
    participant EH as Event<br/>Handler
    participant ES as Event<br/>Store

    Client->>Middleware: POST /orders<br/>X-Correlation-ID: ext-123
    activate Middleware
    Middleware->>Middleware: Store ext-123 in<br/>g.request_correlation_id

    Middleware->>CP: domain.process(PlaceOrder)
    activate CP
    CP->>CP: Resolve correlation_id = ext-123<br/>causation_id = None (root)
    CP->>ES: Append PlaceOrder<br/>[corr=ext-123, cause=None]

    CP->>CH: PlaceOrderHandler._handle()
    activate CH
    Note over CH: g.message_in_context = PlaceOrder message
    CH->>CH: aggregate.raise_(OrderPlaced)
    Note over CH: Event inherits:<br/>corr=ext-123<br/>cause=PlaceOrder.headers.id
    CH->>ES: Append OrderPlaced<br/>[corr=ext-123, cause=cmd-id]
    deactivate CH
    deactivate CP

    Middleware->>Client: 200 OK<br/>X-Correlation-ID: ext-123
    deactivate Middleware

    Note over EH: Server picks up OrderPlaced

    EH->>CP: domain.process(ReserveInventory)
    activate CP
    CP->>CP: Inherit corr=ext-123<br/>from g.message_in_context<br/>cause=OrderPlaced.headers.id
    CP->>ES: Append ReserveInventory<br/>[corr=ext-123, cause=evt-id]
    deactivate CP
```

Every message in the chain shares the same `correlation_id` (`ext-123`),
while each `causation_id` points to the immediate parent message.

---

## Causation chain semantics

The two IDs together form a **causation tree**. The `correlation_id` is the
tree's label; the `causation_id` links define the edges:

```
PlaceOrder [corr=ext-123, cause=None]                <-- root command
  +-- OrderPlaced [corr=ext-123, cause=PlaceOrder.id]
        +-- ReserveInventory [corr=ext-123, cause=OrderPlaced.id]
        |     +-- InventoryReserved [corr=ext-123, cause=ReserveInventory.id]
        +-- NotifyCustomer [corr=ext-123, cause=OrderPlaced.id]
              +-- NotificationSent [corr=ext-123, cause=NotifyCustomer.id]
```

### Propagation rules

| Entry point | `correlation_id` | `causation_id` |
|-------------|-------------------|-----------------|
| `domain.process(cmd)` | Auto-generated or caller-provided | `None` (root) |
| `domain.process(cmd, correlation_id="ext-123")` | `"ext-123"` | `None` (root) |
| Command handler raises event | Inherited from command | Command's `headers.id` |
| Event handler dispatches new command | Inherited from event | Event's `headers.id` |

Before it invokes a command handler or an event handler, Protean stores the
handled message in `g.message_in_context`. Every message that the handler
creates takes its IDs from there, so synchronous and asynchronous processing
produce the same chain.

### Where the IDs live

Both IDs are stored in `DomainMeta`, the domain-specific section of message
metadata:

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:ids"
```

### Traversing the chain programmatically

The event store has three methods that follow the chain:

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:traverse"
```

`trace_causation()` and `trace_effects()` take a `Message` or a message ID
string, such as `"myapp::order-abc123-0.1"`. `trace_causation()` returns the
root command first and the message you passed last. `trace_effects()` orders
the effects by `global_position` and leaves out the message you passed.
`build_causation_tree()` returns the root
[`CausationNode`](../../reference/api/ports/event-store.md#causationnode), or `None` when
no message has that correlation ID.

To get the whole chain in causal order, call `domain.correlation_trace()`. It
wraps `build_causation_tree()` and flattens the tree into a depth-first,
pre-order list (each parent appears before its effects):

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:correlation-trace"
```

### Asserting a chain in tests

`protean.testing.assert_chain()` checks that a correlation chain contains an
exact sequence of message types, in order. Pass type names or the element
classes themselves (their `__type__` is used):

```python
--8<-- "guides/observability/correlation-and-causation/001/domain.py:assert-chain"
```

`assert_chain()` raises `AssertionError` with the expected and actual sequences
when the length or any type does not match. You can check an end-to-end
causation flow in a single assertion.

The [test DSL](../testing/event-sourcing-tests.md) takes a `correlation_id`
too. Pass the same ID to each `process()` call to group the commands under one
business operation. Each call starts its own causation chain, so the command it
processes has `causation_id=None`. `Order` in this example is an event-sourced
aggregate:

```python
--8<-- "guides/observability/correlation-and-causation/005/domain.py:reserve"
--8<-- "guides/observability/correlation-and-causation/005/domain.py:dsl"
```

### CLI inspection

Follow a causal chain from the terminal:

```bash
# Tree view (default) -- shows parent-child causation structure
protean events trace "ext-123" --domain=myapp

# Flat table view -- chronological list with trace columns
protean events trace "ext-123" --flat --domain=myapp
```

[`protean events`](../../reference/cli/data/events.md) describes the command's
options and output, and the `--trace` flag that adds both IDs to
`protean events read` and `protean events search`.

When an aggregate has `fact_events=True`, the tree shows its
[fact event](../domain-definition/events.md#fact-events) beside the domain
event, under the same command.

### Find where a chain stopped

A customer placed an order, and the order was never confirmed. Print the tree
for the correlation ID of the order, and compare it with the full chain:

1. Find the `PlaceOrder` command. If it is missing, the domain stored no
   command with this correlation ID.
2. Find the `OrderPlaced` event under `PlaceOrder`. If it is missing, check the
   command handler of `PlaceOrder`.
3. Find the `ConfirmOrder` command under `OrderPlaced`. If it is missing, check
   the event handler of `OrderPlaced`.
4. Find the `OrderConfirmed` event under `ConfirmOrder`. If it is missing, check
   the command handler of `ConfirmOrder`.

The tree is the same when a handler failed, when it did not run, and when it ran
and created no message. For example, a handler that only sends an email leaves
no node. To tell the cases apart, look for the handler's error. When the server
ran the handler, the error is in the server log. When the handler ran
synchronously, the caller of `domain.process()` got the exception.

---

## Service boundary handling

When one Protean service consumes events from another via subscribers, the
correlation chain must be preserved across the boundary. Protean handles
this automatically.

### Automatic bridging in subscribers

When the server processes an incoming broker message, it reads the
correlation ID from `metadata.domain.correlation_id`, then from
`metadata.correlation_id`, then from a top-level `correlation_id`. It sets the
first ID it finds on the processing context. If the external message has no
correlation ID, the server generates a fresh UUID, so the chain within the
consuming service is still fully traced.

```python
--8<-- "guides/observability/correlation-and-causation/003/domain.py:confirm_payment"
--8<-- "guides/observability/correlation-and-causation/003/domain.py:payments"
```

### Nested command preservation

When a subscriber dispatches multiple commands within a single handler,
Protean preserves the outer message context across each `domain.process()`
call. This prevents the second command from losing the original correlation
chain:

```python
--8<-- "guides/observability/correlation-and-causation/003/domain.py:notify_warehouse"
--8<-- "guides/observability/correlation-and-causation/003/domain.py:fulfillment"
```

---

## Relationship to OpenTelemetry

Protean maintains two distinct tracing layers that complement each other:

| Layer | Location | Purpose | Format |
|-------|----------|---------|--------|
| **Domain tracing** | `DomainMeta.correlation_id` + `causation_id` | Business operation tracking | Flexible strings |
| **Distributed tracing** | `MessageHeaders.traceparent` | Infrastructure span tracking (Jaeger, Datadog) | W3C 32-hex / 16-hex |

The domain metadata carries `correlation_id`. The `traceparent` header holds a
trace ID, a parent span ID and a sampled flag, and does not carry
`correlation_id`.

When OTel is enabled, Protean sets `protean.correlation_id` on all major
spans, and `protean.causation_id` wherever a single parent message is
well-defined. This lets you filter and group spans by business operation in
your APM dashboard.

### OTEL span attribute reference

The following spans carry correlation and causation ID attributes:

| Span name | `protean.correlation_id` | `protean.causation_id` |
|-----------|:------------------------:|:----------------------:|
| `protean.command.process` | Yes | —  |
| `protean.handler.execute` | Yes | Yes |
| `protean.uow.commit` | Yes | Yes |
| `protean.outbox.process` | Yes (when uniform) | Yes (when uniform) |
| `protean.outbox.publish` | Yes | Yes |

"When uniform" means the attribute is set only when all messages in a batch
share the same ID.

For the complete span catalog, see the
[OpenTelemetry integration guide](../server/opentelemetry.md#span-catalog).

---

## Viewing correlation chains in Observatory

The Protean Observatory includes `correlation_id` and `causation_id` in
every `MessageTrace` event. This enables real-time grouping and filtering
of trace events by business operation.

### Timeline view

The Observatory Timeline page supports deep-linking by correlation ID:

```
http://localhost:9000/timeline?correlation=ext-123
```

This opens the correlation chain sub-view, showing a vertical causation tree
of all messages in the chain.

### Trace events that carry correlation context

Most trace event types include `correlation_id` and `causation_id` when
available. Handler and outbox events always carry these fields; acknowledgment
and dead-letter events may have `null` values when correlation context is
not available at the point of emission.

The Observability reference lists the trace
[event types](../../reference/server/observability.md#event-types).

---

## Structured logging setup

`Domain.init()` configures logging so that every log record emitted while
Protean processes a message carries `correlation_id` and `causation_id`. To add
the fields to a logging setup of your own, see
[Disable auto-configuration](../server/logging.md#disable-auto-configuration).

---

## Summary

| Aspect | Detail |
|--------|--------|
| **`correlation_id` format** | Flexible string (UUID4 hex default, or any caller-provided string) |
| **`causation_id` format** | Protean message ID of the parent. An event from an event-sourced aggregate has `<stream>-<version>` (e.g., `myapp::order-abc123-0`). An event from any other aggregate has `<stream>-<version>.<event_number>` (e.g., `myapp::order-abc123-0.1`). A command has a UUID4. A command that a broker subscriber dispatches names the source message id, or the broker delivery id (e.g., `1734567890-0`) when the payload carries no source id. |
| **Auto-generation** | Always. Every chain has a `correlation_id` even if none is supplied |
| **HTTP header** | `X-Correlation-ID` (fallback: `X-Request-ID`), extracted by `DomainContextMiddleware` |
| **Error responses** | `correlation_id` included in JSON body via `register_exception_handlers` |
| **Cross-service** | Automatic bridging through subscribers; generates fresh UUID when source has none |
| **OTEL spans** | `protean.correlation_id` and `protean.causation_id` on all major spans |
| **Observatory** | Every `MessageTrace` event carries both IDs; Timeline supports correlation deep-links |
| **Logging** | `ProteanCorrelationFilter` (stdlib) and `protean_correlation_processor` (structlog) |
| **CLI** | `protean events trace <correlation_id>` with tree and flat views |
| **Programmatic API** | `trace_causation()`, `trace_effects()`, `build_causation_tree()` |

---

!!! seealso "See also"
    **Pattern:** [Message Tracing in Event-Driven Systems](../../patterns/message-tracing.md): Design considerations, format decisions, and multi-service strategies.

    **Guide:** [OpenTelemetry Integration](../server/opentelemetry.md): Full span catalog, metrics, APM setup, and TraceParent propagation.

    **Guide:** [Logging](../server/logging.md): Configure logging, enrich wide events, and disable auto-configuration.

    **Reference:** [Logging](../../reference/logging.md): `[logging]` config keys, framework logger catalog, event schemas, redaction, trace-context fields.

    **Explanation:** [Logging concepts](../../concepts/observability/logging.md): Wide events, query-oriented field design, high-cardinality backends, redaction as a pipeline stage.

    **Reference:** [Observability](../../reference/server/observability.md): TraceEmitter, Observatory server, SSE streaming, and Prometheus metrics.

    **Reference:** [`protean events trace`](../../reference/cli/data/events.md): CLI command for following causal chains.
