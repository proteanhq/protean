# Correlation and causation IDs

CQRS ES

Every command and event in Protean carries two tracing identifiers (`correlation_id` and `causation_id`) that let you reconstruct the full causal history of any business operation.

## The out-of-the-box guarantee

Protean generates and propagates correlation and causation IDs automatically. No opt-in configuration, no manual wiring. The moment you call `domain.process()`, every command and event in the resulting chain carries both IDs:

- **`correlation_id`**: A constant identifier shared by *every* message in the chain. It answers: "Which business operation does this message belong to?"
- **`causation_id`**: The `headers.id` of the *immediate parent* message. It answers: "What directly caused this message?"

Take a small order domain. The command handler for `PlaceOrder` raises `OrderPlaced`. An event handler reacts to `OrderPlaced` by dispatching `ConfirmOrder`:

```
from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="Shipping")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "PLACED"


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId


class ConfirmOrder(Command, part_of=Order):
    order_id: OrderId


class OrderConfirmed(Event, part_of=Order):
    order_id: OrderId


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id, items=command.items)
        order.raise_(OrderPlaced(order_id=order.order_id))
        current_domain.repository_for(Order).add(order)

    @handle(ConfirmOrder)
    def confirm(self, command: ConfirmOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "CONFIRMED"
        order.raise_(OrderConfirmed(order_id=order.order_id))
        repo.add(order)


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def confirm_order(self, event: OrderPlaced) -> None:
        current_domain.process(ConfirmOrder(order_id=event.order_id))
```

Placing an order takes one call:

```
def place_order(items):
    # This is all you need. Both IDs are set automatically.
    domain.process(PlaceOrder(customer_id="cust-123", items=items))
```

When no external `correlation_id` is provided, Protean generates a UUID4 hex string (32 characters, no dashes). Every downstream event and command inherits it. You never need to check for `None`.

______________________________________________________________________

## Passing correlation IDs from external callers

In production, the `correlation_id` typically originates outside Protean, from an API gateway, frontend client, or upstream service. There are two ways to pass it in.

### Explicitly via `domain.process()`

Pass the `correlation_id` parameter directly:

```
def place_order_from_gateway(items):
    domain.process(
        PlaceOrder(customer_id="cust-123", items=items),
        correlation_id="req-abc-123-from-gateway",
    )
```

### Automatically via HTTP headers

When using the `DomainContextMiddleware` with FastAPI, the middleware extracts `X-Correlation-ID` (falling back to `X-Request-ID`) from the incoming request and stores it in the global context. `current_domain.process()` reads the ID from the global context automatically:

```
from typing import Any

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

from protean import Aggregate, Command, CommandHandler, current_domain
from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()
router = APIRouter()


class PlaceOrderRequest(BaseModel):
    customer_id: str
    items: list[dict]


app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/orders": domain},
)


@router.post("/orders")
async def place_order(request: PlaceOrderRequest):
    # No need to extract headers: the middleware already did it.
    # The correlation ID flows through automatically.
    current_domain.process(PlaceOrder(**request.model_dump()))


app.include_router(router)
```

The middleware also injects `X-Correlation-ID` into the response, reflecting the ID that was actually used (from header, explicit param, or auto-generated).

### Error responses include correlation ID

When `register_exception_handlers` is used alongside `DomainContextMiddleware`, error responses automatically include `correlation_id` in the JSON body. API consumers can correlate errors with the originating request without inspecting response headers:

```
{
  "error": "Order not found",
  "correlation_id": "ext-123"
}
```

This works for all Protean exception types (`ValidationError`, `ObjectNotFoundError`, `InvalidStateError`, `InvalidOperationError`, `InvalidDataError`, and plain `ValueError`). The body `correlation_id` matches the `X-Correlation-ID` response header. Routes outside a domain context do not include the field.

### Priority of correlation ID sources

When multiple sources provide a correlation ID, Protean resolves them in this order:

1. **Explicit `correlation_id` parameter** on `domain.process()`, highest priority
1. **Parent message context** (`g.message_in_context`), used when an event handler dispatches a new command
1. **HTTP request header** (`g.request_correlation_id`), set by `DomainContextMiddleware`
1. **Auto-generated UUID4 hex**: Fallback when none of the above is present

______________________________________________________________________

## Full propagation flow

The following diagram shows how `correlation_id` and `causation_id` flow through a typical command-event chain, starting from an HTTP request:

Every message in the chain shares the same `correlation_id` (`ext-123`), while each `causation_id` points to the immediate parent message.

______________________________________________________________________

## Causation chain semantics

The two IDs together form a **causation tree**. The `correlation_id` is the tree's label; the `causation_id` links define the edges:

```
PlaceOrder [corr=ext-123, cause=None]                <-- root command
  +-- OrderPlaced [corr=ext-123, cause=PlaceOrder.id]
        +-- ReserveInventory [corr=ext-123, cause=OrderPlaced.id]
        |     +-- InventoryReserved [corr=ext-123, cause=ReserveInventory.id]
        +-- NotifyCustomer [corr=ext-123, cause=OrderPlaced.id]
              +-- NotificationSent [corr=ext-123, cause=NotifyCustomer.id]
```

### Propagation rules

| Entry point                                     | `correlation_id`                  | `causation_id`         |
| ----------------------------------------------- | --------------------------------- | ---------------------- |
| `domain.process(cmd)`                           | Auto-generated or caller-provided | `None` (root)          |
| `domain.process(cmd, correlation_id="ext-123")` | `"ext-123"`                       | `None` (root)          |
| Command handler raises event                    | Inherited from command            | Command's `headers.id` |
| Event handler dispatches new command            | Inherited from event              | Event's `headers.id`   |

Before it invokes a command handler or an event handler, Protean stores the handled message in `g.message_in_context`. Every message that the handler creates takes its IDs from there, so synchronous and asynchronous processing produce the same chain.

### Where the IDs live

Both IDs are stored in `DomainMeta`, the domain-specific section of message metadata:

```
def trace_ids(event, message):
    # On a command or event object
    event_ids = (
        event._metadata.domain.correlation_id,  # "ext-123"
        event._metadata.domain.causation_id,  # the causing message's headers.id
    )

    # On a deserialized Message
    message_ids = (
        message.metadata.domain.correlation_id,
        message.metadata.domain.causation_id,
    )
    return event_ids, message_ids
```

### Traversing the chain programmatically

The event store has three methods that follow the chain:

```
def traverse(some_message, command_message):
    store = domain.event_store

    # Walk UP from a message to the root command
    chain = store.trace_causation(some_message)
    # Returns [root_command, ..., target_message]

    # Walk DOWN from a command to find all its effects
    effects = store.trace_effects(command_message)
    # Returns downstream events/commands in chronological order

    # Find only the messages the command caused directly
    direct = store.trace_effects(command_message, recursive=False)

    # Build the full tree for a correlation ID
    root = store.build_causation_tree("ext-123")
    # Returns a CausationNode with .children recursively populated

    return chain, effects, direct, root
```

`trace_causation()` and `trace_effects()` take a `Message` or a message ID string, such as `"myapp::order-abc123-0.1"`. `trace_causation()` returns the root command first and the message you passed last. `trace_effects()` orders the effects by `global_position` and leaves out the message you passed. `build_causation_tree()` returns the root [`CausationNode`](https://docs.proteanhq.com/dev/reference/api/ports/event-store/#causationnode), or `None` when no message has that correlation ID.

To get the whole chain in causal order, call `domain.correlation_trace()`. It wraps `build_causation_tree()` and flattens the tree into a depth-first, pre-order list (each parent appears before its effects):

```
def print_chain():
    chain = domain.correlation_trace("ext-123")
    for node in chain:
        print(f"{node.kind}: {node.message_type}")
    # Returns [] when no messages match the correlation ID.
```

### Asserting a chain in tests

`protean.testing.assert_chain()` checks that a correlation chain contains an exact sequence of message types, in order. Pass type names or the element classes themselves (their `__type__` is used):

```
from protean.testing import assert_chain


def check_order_chain(correlation_id):
    chain = domain.correlation_trace(correlation_id)

    # Compare against element classes...
    assert_chain(chain, [PlaceOrder, OrderPlaced, ConfirmOrder, OrderConfirmed])

    # ...or against fully-qualified type strings:
    assert_chain(
        chain,
        [
            "Shipping.PlaceOrder.v1",
            "Shipping.OrderPlaced.v1",
            "Shipping.ConfirmOrder.v1",
            "Shipping.OrderConfirmed.v1",
        ],
    )
```

`assert_chain()` raises `AssertionError` with the expected and actual sequences when the length or any type does not match. You can check an end-to-end causation flow in a single assertion.

The [test DSL](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md) takes a `correlation_id` too. Pass the same ID to each `process()` call to group the commands under one business operation. Each call starts its own causation chain, so the command it processes has `causation_id=None`. `Order` in this example is an event-sourced aggregate:

```
class ReserveInventory(Command, part_of=Order):
    order_id: OrderId


from protean.testing import given


def place_and_reserve():
    result = given(Order).process(
        PlaceOrder(customer_id="cust-1", items=[{"sku": "BOOK-1", "qty": 2}]),
        correlation_id="checkout-42",
    )
    assert result.events.types == [OrderPlaced]

    # Group the next command under the same correlation_id
    result.process(
        ReserveInventory(order_id=result.aggregate.order_id),
        correlation_id="checkout-42",
    )
    return result
```

### CLI inspection

Follow a causal chain from the terminal:

```
# Tree view (default) -- shows parent-child causation structure
protean events trace "ext-123" --domain=myapp

# Flat table view -- chronological list with trace columns
protean events trace "ext-123" --flat --domain=myapp
```

[`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) describes the command's options and output, and the `--trace` flag that adds both IDs to `protean events read` and `protean events search`.

When an aggregate has `fact_events=True`, the tree shows its [fact event](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events) beside the domain event, under the same command.

### Find where a chain stopped

A customer placed an order, and the order was never confirmed. Print the tree for the correlation ID of the order, and compare it with the full chain:

1. Find the `PlaceOrder` command. If it is missing, the domain stored no command with this correlation ID.
1. Find the `OrderPlaced` event under `PlaceOrder`. If it is missing, check the command handler of `PlaceOrder`.
1. Find the `ConfirmOrder` command under `OrderPlaced`. If it is missing, check the event handler of `OrderPlaced`.
1. Find the `OrderConfirmed` event under `ConfirmOrder`. If it is missing, check the command handler of `ConfirmOrder`.

The tree is the same when a handler failed, when it did not run, and when it ran and created no message. For example, a handler that only sends an email leaves no node. To tell the cases apart, look for the handler's error. When the server ran the handler, the error is in the server log. When the handler ran synchronously, the caller of `domain.process()` got the exception.

______________________________________________________________________

## Service boundary handling

When one Protean service consumes events from another via subscribers, the correlation chain must be preserved across the boundary. Protean handles this automatically.

### Automatic bridging in subscribers

When the server processes an incoming broker message, it reads the correlation ID from `metadata.domain.correlation_id`, then from `metadata.correlation_id`, then from a top-level `correlation_id`. It sets the first ID it finds on the processing context. If the external message has no correlation ID, the server generates a fresh UUID, so the chain within the consuming service is still fully traced.

```
class ConfirmPayment(Command, part_of=Order):
    order_id: OrderId


class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, message):
        # The correlation_id from the source service is already in context.
        # Any commands dispatched here inherit it automatically.
        domain.process(
            ConfirmPayment(order_id=message["order_id"]),
        )
```

### Nested command preservation

When a subscriber dispatches multiple commands within a single handler, Protean preserves the outer message context across each `domain.process()` call. This prevents the second command from losing the original correlation chain:

```
class NotifyWarehouse(Command, part_of=Order):
    order_id: OrderId


class FulfillmentSubscriber(Subscriber, stream="fulfillment"):
    def __call__(self, message):
        # Both commands inherit the same correlation_id from the broker message.
        domain.process(ReserveInventory(order_id=message["order_id"]))
        domain.process(NotifyWarehouse(order_id=message["order_id"]))
```

______________________________________________________________________

## Relationship to OpenTelemetry

Protean maintains two distinct tracing layers that complement each other:

| Layer                   | Location                                     | Purpose                                        | Format              |
| ----------------------- | -------------------------------------------- | ---------------------------------------------- | ------------------- |
| **Domain tracing**      | `DomainMeta.correlation_id` + `causation_id` | Business operation tracking                    | Flexible strings    |
| **Distributed tracing** | `MessageHeaders.traceparent`                 | Infrastructure span tracking (Jaeger, Datadog) | W3C 32-hex / 16-hex |

The domain metadata carries `correlation_id`. The `traceparent` header holds a trace ID, a parent span ID and a sampled flag, and does not carry `correlation_id`.

When OTel is enabled, Protean sets `protean.correlation_id` on all major spans, and `protean.causation_id` wherever a single parent message is well-defined. This lets you filter and group spans by business operation in your APM dashboard.

### OTEL span attribute reference

The following spans carry correlation and causation ID attributes:

| Span name                 | `protean.correlation_id` | `protean.causation_id` |
| ------------------------- | ------------------------ | ---------------------- |
| `protean.command.process` | Yes                      | —                      |
| `protean.handler.execute` | Yes                      | Yes                    |
| `protean.uow.commit`      | Yes                      | Yes                    |
| `protean.outbox.process`  | Yes (when uniform)       | Yes (when uniform)     |
| `protean.outbox.publish`  | Yes                      | Yes                    |

"When uniform" means the attribute is set only when all messages in a batch share the same ID.

For the complete span catalog, see the [OpenTelemetry integration guide](https://docs.proteanhq.com/dev/guides/server/opentelemetry/#span-catalog).

______________________________________________________________________

## Viewing correlation chains in Observatory

The Protean Observatory includes `correlation_id` and `causation_id` in every `MessageTrace` event. This enables real-time grouping and filtering of trace events by business operation.

### Timeline view

The Observatory Timeline page supports deep-linking by correlation ID:

```
http://localhost:9000/timeline?correlation=ext-123
```

This opens the correlation chain sub-view, showing a vertical causation tree of all messages in the chain.

### Trace events that carry correlation context

Most trace event types include `correlation_id` and `causation_id` when available. Handler and outbox events always carry these fields; acknowledgment and dead-letter events may have `null` values when correlation context is not available at the point of emission.

The Observability reference lists the trace [event types](https://docs.proteanhq.com/dev/reference/server/observability/#event-types).

______________________________________________________________________

## Structured logging setup

`Domain.init()` configures logging so that every log record emitted while Protean processes a message carries `correlation_id` and `causation_id`. To add the fields to a logging setup of your own, see [Disable auto-configuration](https://docs.proteanhq.com/dev/guides/server/logging/#disable-auto-configuration).

______________________________________________________________________

## Summary

| Aspect                      | Detail                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **`correlation_id` format** | Flexible string (UUID4 hex default, or any caller-provided string)                                                                                                                                                                                                                                                                                                                                                                          |
| **`causation_id` format**   | Protean message ID of the parent. An event from an event-sourced aggregate has `<stream>-<version>` (e.g., `myapp::order-abc123-0`). An event from any other aggregate has `<stream>-<version>.<event_number>` (e.g., `myapp::order-abc123-0.1`). A command has a UUID4. A command that a broker subscriber dispatches names the source message id, or the broker delivery id (e.g., `1734567890-0`) when the payload carries no source id. |
| **Auto-generation**         | Always. Every chain has a `correlation_id` even if none is supplied                                                                                                                                                                                                                                                                                                                                                                         |
| **HTTP header**             | `X-Correlation-ID` (fallback: `X-Request-ID`), extracted by `DomainContextMiddleware`                                                                                                                                                                                                                                                                                                                                                       |
| **Error responses**         | `correlation_id` included in JSON body via `register_exception_handlers`                                                                                                                                                                                                                                                                                                                                                                    |
| **Cross-service**           | Automatic bridging through subscribers; generates fresh UUID when source has none                                                                                                                                                                                                                                                                                                                                                           |
| **OTEL spans**              | `protean.correlation_id` and `protean.causation_id` on all major spans                                                                                                                                                                                                                                                                                                                                                                      |
| **Observatory**             | Every `MessageTrace` event carries both IDs; Timeline supports correlation deep-links                                                                                                                                                                                                                                                                                                                                                       |
| **Logging**                 | `ProteanCorrelationFilter` (stdlib) and `protean_correlation_processor` (structlog)                                                                                                                                                                                                                                                                                                                                                         |
| **CLI**                     | `protean events trace <correlation_id>` with tree and flat views                                                                                                                                                                                                                                                                                                                                                                            |
| **Programmatic API**        | `trace_causation()`, `trace_effects()`, `build_causation_tree()`                                                                                                                                                                                                                                                                                                                                                                            |

______________________________________________________________________

See also

**Pattern:** [Message Tracing in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Design considerations, format decisions, and multi-service strategies.

**Guide:** [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md): Full span catalog, metrics, APM setup, and TraceParent propagation.

**Guide:** [Logging](https://docs.proteanhq.com/dev/guides/server/logging/index.md): Configure logging, enrich wide events, and disable auto-configuration.

**Reference:** [Logging](https://docs.proteanhq.com/dev/reference/logging/index.md): `[logging]` config keys, framework logger catalog, event schemas, redaction, trace-context fields.

**Explanation:** [Logging concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/index.md): Wide events, query-oriented field design, high-cardinality backends, redaction as a pipeline stage.

**Reference:** [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): TraceEmitter, Observatory server, SSE streaming, and Prometheus metrics.

**Reference:** [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): CLI command for following causal chains.
