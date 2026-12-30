# Message Tracing in Event-Driven Systems

Message tracing records two metadata fields on every command and event: `correlation_id` names the business operation a message belongs to, and `causation_id` names the message that caused it. In an event-driven system one user action often triggers a chain of commands and events across several aggregates and services. The two fields let you rebuild that chain without joining log entries, database records and event store messages by hand.

## The Problem

Consider an e-commerce checkout: placing an order triggers payment processing, inventory reservation, and shipping notification. If the shipping notification fails, you need to answer:

1. **Which user request caused this?** (correlation)
1. **What was the immediate trigger?** (causation)
1. **What other effects did that request produce?** (chain traversal)

Without explicit tracing, the only clue is `origin_stream`, a single string recording where a command came from. That tells you the source aggregate but not the full chain.

## The Pattern

Attach two identifiers to every command and event:

- **`correlation_id`**: Constant across the entire causal chain. Generated at the earliest entry point (often the API gateway or frontend) and carried through every subsequent message. All messages belonging to the same business operation share one `correlation_id`.
- **`causation_id`**: Points to the immediate parent. When a command handler raises an event, the event's `causation_id` is the command's message ID. When an event handler dispatches a new command, the command's `causation_id` is the event's message ID.

Together, the two identifiers form a **causation tree**:

```
PlaceOrder [corr=X, cause=None]              <-- root command
  +-- OrderPlaced [corr=X, cause=PlaceOrder.id]
        +-- ReserveInventory [corr=X, cause=OrderPlaced.id]
        |     +-- InventoryReserved [corr=X, cause=ReserveInventory.id]
        +-- NotifyCustomer [corr=X, cause=OrderPlaced.id]
              +-- NotificationSent [corr=X, cause=NotifyCustomer.id]
```

## Design Decisions

### Where to Generate correlation_id

The `correlation_id` should be generated as early as possible, ideally by the caller (API gateway, frontend, CLI). This lets you trace a request from the moment it enters the system.

The examples on this page use this ordering domain. Commands are processed synchronously, so `domain.process()` returns the command handler's result:

```
from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Subscriber,
    apply,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="MyApp", config={"command_processing": "sync"})


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class InventoryReserved(Event, part_of="Order"):
    order_id: OrderId


class PaymentConfirmed(Event, part_of="Order"):
    order_id: OrderId


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "NEW"

    @apply
    def when_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.items
        self.status = "PLACED"

    @apply
    def when_reserved(self, event: InventoryReserved) -> None:
        self.status = "RESERVED"

    @apply
    def when_paid(self, event: PaymentConfirmed) -> None:
        self.status = "PAID"


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class ReserveInventory(Command, part_of=Order):
    order_id: OrderId


class ConfirmPayment(Command, part_of=Order):
    order_id: OrderId


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        order = Order()
        order.raise_(
            OrderPlaced(
                order_id=order.order_id,
                customer_id=command.customer_id,
                items=command.items,
            )
        )
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(ReserveInventory)
    def reserve(self, command: ReserveInventory):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.raise_(InventoryReserved(order_id=order.order_id))
        repo.add(order)

    @handle(ConfirmPayment)
    def confirm_payment(self, command: ConfirmPayment):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.raise_(PaymentConfirmed(order_id=order.order_id))
        repo.add(order)


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced) -> None:
        current_domain.process(ReserveInventory(order_id=event.order_id))
```

A FastAPI endpoint reads the caller's ID from the `X-Correlation-ID` header:

```
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header
from pydantic import BaseModel

router = APIRouter()


class PlaceOrderRequest(BaseModel):
    customer_id: str
    items: list[dict]


@router.post("/orders", status_code=201)
def place_order(
    body: PlaceOrderRequest,
    x_correlation_id: Annotated[str | None, Header()] = None,
):
    # Fallback: generate at the API boundary
    correlation_id = x_correlation_id or uuid4().hex
    order_id = domain.process(
        PlaceOrder(**body.model_dump()),
        correlation_id=correlation_id,
    )
    return {"order_id": order_id, "correlation_id": correlation_id}
```

If no external `correlation_id` is provided, Protean generates one automatically when `domain.process()` is called. This means every message chain always has a `correlation_id`. You never have to check for `None`.

### Format: Flexible Strings, Not UUIDs

The `correlation_id` is a flexible string, not strictly a UUID. It can be:

- A UUID4 hex (`a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6`), Protean's default
- A request ID from an API gateway (`req-abc-123-def`)
- A trace ID from an external tracing system (`00-4bf92f3577b34da6a3ce929d0e0e4736-...`)

This flexibility lets you integrate with existing infrastructure without reformatting IDs.

The `causation_id` holds the ID of the message that caused this one. An event ID names its stream and version (`myapp::order-abc123-0.1`). A command ID is a UUID4 (`3f2b8c1e-7d4a-4e6b-9c5f-1a2b3c4d5e6f`).

### Separation from W3C TraceParent

Protean supports W3C `TraceParent` in `MessageHeaders.traceparent` for integration with distributed tracing tools (Jaeger, Zipkin, Datadog). The domain-level `correlation_id` and `causation_id` serve a different purpose:

| Concern      | Domain tracing                               | Distributed tracing          |
| ------------ | -------------------------------------------- | ---------------------------- |
| **Location** | `DomainMeta.correlation_id` / `causation_id` | `MessageHeaders.traceparent` |
| **Purpose**  | Business operation tracking                  | Infrastructure span tracking |
| **Format**   | Flexible strings                             | W3C 32-hex / 16-hex          |
| **Required** | Always present                               | Optional integration         |

The domain metadata carries `correlation_id` and `causation_id`. When OpenTelemetry is enabled, Protean's command, handler, Unit of Work and outbox spans record `correlation_id` as the attribute `protean.correlation_id`. Handler, Unit of Work and outbox spans also record `causation_id` as `protean.causation_id`. A span leaves an attribute out when it has no ID to record, such as when no message is in context or an outbox batch mixes IDs. The `traceparent` header holds a trace ID, a parent span ID and a sampled flag, and carries neither ID. You cannot store `causation_id` in `TraceParent.parent_id`. A Protean message ID is a stream-based string or a 36-character UUID4, and `TraceParent.parent_id` takes a 16-hex-char span ID.

## Protean's Implementation

Protean sets both IDs on every command and event it creates, in synchronous and asynchronous processing. [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) has the propagation rules, the event store methods that walk a chain up and down, and the test helpers that check one. [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/#protean-events-trace) prints a chain in the terminal.

## When to Use External Correlation IDs

**Always prefer external IDs when available.** If your API gateway or frontend generates request IDs, pass them through as `correlation_id`. This gives you end-to-end traceability from the user's browser to the last event handler.

Generate IDs at the Protean boundary only when:

- The entry point is a scheduled job or cron task
- The message originates from an external system that doesn't provide trace IDs
- You're in development/testing and don't have an API gateway

## Multi-Service Tracing

When one Protean service consumes events from another (via subscribers), the `correlation_id` from the source event should be forwarded. A subscriber receives the published message as a `dict`:

```
class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, message: dict) -> None:
        # A message from a system outside Protean may have no domain metadata,
        # a null one, or a blank correlation ID
        metadata = message.get("metadata") or {}
        domain_metadata = metadata.get("domain") or {}
        correlation_id = domain_metadata.get("correlation_id") or None

        current_domain.process(
            ConfirmPayment(order_id=message["data"]["order_id"]),
            correlation_id=correlation_id,
        )
```

With the forwarded `correlation_id`, you can follow one causal chain across service boundaries. When the Engine delivers a broker message, it already puts the message's `correlation_id` in context before it calls the subscriber. So a command the subscriber processes picks up that `correlation_id`. Passing it explicitly keeps the link when the subscriber runs some other way, such as a direct call in a test or a script. [Automatic bridging in subscribers](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#automatic-bridging-in-subscribers) says where the Engine looks for the ID.

## Key Takeaways

- **`correlation_id`** groups all messages from one business operation. Generate early, propagate everywhere.
- **`causation_id`** links each message to its direct parent, forming a tree.
- Protean propagates both IDs automatically. You only need to supply an external `correlation_id` at the entry point if you have one.
- Use `trace_causation()`, `trace_effects()`, and `build_causation_tree()` to traverse chains programmatically.
- Use `protean events trace` to follow a full chain in the event store.
- Prefer external (caller-provided) correlation IDs for end-to-end traceability across services.

______________________________________________________________________

Related reading

**Guide:** [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Supply, read, trace and test the IDs, and see them in HTTP headers, OTEL spans, the Observatory and logs.

**Reference:** [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): CLI command for following causal chains.

**Internals:** [Causation Chain Traversal](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/#causation-chain-traversal): Algorithm details for `trace_causation`, `trace_effects`, and `build_causation_tree`.

**Related patterns:**

- [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md): Process managers use correlation to track multi-step workflows.
- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Subscribers as anti-corruption layers, where correlation IDs bridge services.
