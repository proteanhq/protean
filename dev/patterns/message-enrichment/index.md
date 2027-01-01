# Enrich Messages with Cross-Cutting Metadata

## The Problem

Events and commands in a domain-driven system carry a business payload. The fields that matter to the domain model. But downstream processing often needs more than the business payload. Multi-tenant applications need to know which tenant an event belongs to. Audit systems need the user who triggered the change. Distributed tracing requires request IDs that thread through every message in a chain. Feature flag evaluations may need to travel with the event so that handlers apply the same flags that were active when the event was raised.

The naive solution is to add these fields directly to every event and command class:

```
# fragment
class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str
    items: list[Any]
    total: float | None = None

    # Cross-cutting concerns polluting the domain model
    tenant_id: str
    user_id: str | None = None
    request_id: str | None = None
    feature_flags: dict[str, Any] = field(default_factory=dict)
```

This creates several problems:

- **Domain model pollution**: The `OrderPlaced` event now mixes business facts (`order_id`, `items`, `total`) with infrastructure concerns (`tenant_id`, `request_id`, `feature_flags`). The event's purpose (recording what happened in the business) is diluted by operational plumbing.
- **Repetition across every event and command**: Every event class needs the same cross-cutting fields. Every `raise_()` call must populate them. Every command must carry them. Miss one, and downstream processing silently loses context.
- **Coupling between domain logic and operational context**: The aggregate's `place()` method now needs to know about tenants, users, and feature flags. It reaches into request-scoped globals to populate fields that have nothing to do with order placement.
- **Schema evolution friction**: Adding a new cross-cutting field (say, `deployment_version`) requires updating every event class, every `raise_()` call, and every handler that reads the field. The change fans out across the entire domain.
- **Testing complexity**: Unit tests for business logic must now construct events with tenant IDs, user IDs, and request IDs, even when testing something as simple as "placing an order emits `OrderPlaced`."

The root cause: **cross-cutting metadata is being treated as domain data instead of message infrastructure.**

______________________________________________________________________

## The Pattern

Separate cross-cutting metadata from the domain model by using **message enrichment hooks**. Register functions that automatically inject operational context into every event and command, storing it in `metadata.extensions` rather than in the event's business payload.

```
Domain Model                    Enrichment Layer               Message Store
┌─────────────────┐             ┌──────────────────┐          ┌──────────────┐
│ OrderPlaced     │  raise_()   │ Event Enrichers   │          │ Event Store  │
│  order_id       │ ──────────► │  +tenant_id       │ ──────►  │  payload:    │
│  customer_id    │             │  +user_id         │          │   order_id   │
│  items          │             │  +request_id      │          │  extensions: │
│  total          │             │                   │          │   tenant_id  │
│                 │             │ (from g context)  │          │   user_id    │
└─────────────────┘             └──────────────────┘          └──────────────┘
```

Enrichers read from ambient context (Protean's `g`), so neither the event payload nor the aggregate has to carry operational data. Handlers read the result from `metadata.extensions`. [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md) shows how to write and register an enricher.

The result: the domain model stays clean. Every event and command automatically carries the operational context that infrastructure needs. Adding a new cross-cutting concern means registering one enricher, not updating every event class.

______________________________________________________________________

## Applying the Pattern

### Setting Up Tenant Context

In a multi-tenant SaaS application, every request arrives with a tenant identifier, typically extracted from an authentication token, a request header, or a subdomain. The application stores this in Protean's global context `g` early in the request lifecycle.

```
# middleware.py -- FastAPI middleware that sets tenant context

from uuid import uuid4

from protean.utils.globals import g


# A stand-in token format, "<tenant>:<user>", in place of a real auth library.
def decode_tenant_from_token(token: str) -> str:
    return token.split(":")[0]


def decode_user_from_token(token: str) -> str:
    return token.split(":")[1]


class TenantContextMiddleware:
    """Extract tenant_id from the auth token and store it in g."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            # Extract tenant from auth header (simplified)
            headers = dict(scope.get("headers", []))
            token = headers.get(b"authorization", b"").decode()
            tenant_id = decode_tenant_from_token(token)
            user_id = decode_user_from_token(token)

            g.tenant_id = tenant_id
            g.user_id = user_id
            g.request_id = headers.get(b"x-request-id", b"").decode() or str(uuid4())

        await self.app(scope, receive, send)
```

### Registering Enrichers

With tenant context in `g`, register enrichers that copy `tenant_id`, `user_id` and `request_id` into every event and command, as [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#registration) shows.

### Clean Domain Model

With enrichers handling cross-cutting metadata, the domain model carries only business data:

```
from protean.exceptions import ValidationError

class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int
    price: float


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    status: str = "draft"
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    total: float = 0.0

    def add_item(self, product_id: str, quantity: int, price: float) -> None:
        self.items.append(
            OrderItem(product_id=product_id, quantity=quantity, price=price)
        )

    def place(self) -> None:
        """Place the order and emit a domain event."""
        self._validate_can_place()
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                items=[item.to_dict() for item in self.items],
                total=self.total,
            )
        )

    def _validate_can_place(self) -> None:
        if not self.items:
            raise ValidationError({"items": ["An order needs at least one item"]})


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float | None = None
    # No tenant_id, no user_id, no request_id.
    # Enrichers handle that.
```

When `order.place()` calls `raise_()`, Protean runs all registered event enrichers. The resulting event has:

- **Payload:** `order_id`, `customer_id`, `items`, `total`
- **Extensions:** `tenant_id`, `user_id`, `request_id`

### Consuming Enriched Metadata

Downstream handlers access extensions from the message metadata. In async processing, the server deserializes the stored message and enriched extensions are available on the message object.

#### Tenant-Scoped Event Handler

The handler belongs to `Inventory` but reacts to an `Order` event, so it sets `stream_category` to the order stream:

```
class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    reservations: list[dict[str, Any]] = field(default_factory=list)

    def reserve(self, order_id: str, quantity: int, tenant_id: str) -> None:
        self.reservations = [
            *self.reservations,
            {"order_id": order_id, "quantity": quantity, "tenant_id": tenant_id},
        ]


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="saasapp::order",
):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # Access enriched metadata from the message in context
        tenant_id = g.message_in_context.metadata.extensions.get("tenant_id")

        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(
                order_id=event.order_id,
                quantity=item["quantity"],
                tenant_id=tenant_id,  # Pass to domain logic if needed
            )
            repo.add(inventory)
```

#### Audit-Aware Projector

```
class OrderAuditProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    action: str
    performed_by: str | None = None
    request_id: str | None = None
    tenant_id: str | None = None
    timestamp: datetime.datetime | None = None


class OrderAuditProjector(
    Projector,
    projector_for=OrderAuditProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        extensions = g.message_in_context.metadata.extensions

        repo = current_domain.repository_for(OrderAuditProjection)
        repo.add(
            OrderAuditProjection(
                order_id=event.order_id,
                action="placed",
                performed_by=extensions.get("user_id", "unknown"),
                request_id=extensions.get("request_id"),
                tenant_id=extensions.get("tenant_id"),
                timestamp=g.message_in_context.metadata.headers.time,
            )
        )
```

### Conditional Enrichment

Enrichers can inspect the event or aggregate to decide what metadata to add. This is useful when different event types need different extensions:

```
ENABLED_FLAGS = {"new_pricing_model"}


def is_feature_enabled(name: str) -> bool:
    return name in ENABLED_FLAGS


@domain.event_enricher
def enrich_with_feature_flags(event, aggregate):
    """Attach active feature flags only for events that need them."""
    # Only enrich billing-related events
    if event.__class__.__name__ in ("InvoiceGenerated", "PaymentProcessed"):
        return {
            "feature_flags": {
                "new_pricing_model": is_feature_enabled("new_pricing_model"),
                "tax_v2": is_feature_enabled("tax_v2"),
            }
        }
    return {}
```

### Combining Enrichers with Correlation IDs

Message enrichment complements Protean's built-in [message tracing](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md). Protean stores correlation and causation IDs in `metadata.domain` and sets them automatically. Extensions hold *additional* context that the framework does not manage:

```
@domain.event_enricher
def enrich_with_tracing(event, aggregate):
    """Bridge domain enrichment with external distributed tracing."""
    traceparent = getattr(g, "traceparent", None)
    return {
        "trace_id": traceparent.trace_id if traceparent else None,
        "span_id": traceparent.parent_id if traceparent else None,
    }
```

This lets you correlate domain events with infrastructure spans in tools like Jaeger, Zipkin, or Datadog, while keeping the domain model free of tracing infrastructure.

### Functional Registration

For enrichers that you define in a separate module or register conditionally, call the [`register_*` methods](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#registration) in place of the decorators.

### Stamping Fields on the Aggregate

Command and event enrichers add to message metadata. To set fields on the aggregate itself, such as `updated_by`, register an aggregate enricher with `@domain.aggregate_enricher`. It receives the aggregate just before a repository saves it and sets fields on it in place. See [Stamp fields on an aggregate before a save](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#aggregate-pre-persist-enrichers) and [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md).

### Testing with Enrichers

A test that checks enriched metadata sets the values on `g` first and then reads the event's [extensions](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#accessing-extensions).

### End-to-End: Multi-Tenant SaaS

Putting it all together, here is the flow for a multi-tenant order placement:

```
1. HTTP Request arrives
   ├── Middleware extracts tenant_id, user_id, request_id
   └── Stores them in g

2. API endpoint calls domain.process(PlaceOrder(...))
   ├── Command enrichers run → extensions: {tenant_id, user_id, request_id}
   ├── Command is stored in event store with extensions
   └── Command handler invoked

3. Handler calls order.place()
   ├── Aggregate raises OrderPlaced
   ├── Event enrichers run → extensions: {tenant_id, user_id, request_id}
   └── Event stored in aggregate._events

4. UoW commits
   ├── Events written to event store (with extensions)
   └── Outbox records created (with extensions)

5. Server picks up events
   ├── Event handler reads extensions from g.message_in_context
   ├── Projector builds tenant-scoped audit trail
   └── Extensions available for filtering, routing, and observability
```

______________________________________________________________________

## Anti-Patterns

### Adding Tenant ID to Every Event Class

```
# fragment
# Anti-pattern: cross-cutting fields in event payload

class OrderPlaced(Event, part_of=Order):
    order_id: str
    tenant_id: str                 # Infrastructure concern
    user_id: str | None = None     # Infrastructure concern
    request_id: str | None = None  # Infrastructure concern
    items: list[Any]
    total: float | None = None
```

Every event class repeats the same fields. Every `raise_()` call must populate them. The event schema mixes business facts with operational plumbing. When you add a new cross-cutting field, every event class and every `raise_()` call must change.

**Fix:** Remove cross-cutting fields from the event payload. Register enrichers that inject them into `metadata.extensions`.

### Accessing g Directly in Domain Logic

```
# fragment
# Anti-pattern: aggregate reaching into request context

class Order(Aggregate):
    def place(self) -> None:
        self.status = "placed"
        self.raise_(OrderPlaced(
            order_id=self.order_id,
            customer_id=self.customer_id,
            items=[item.to_dict() for item in self.items],
            total=self.total,
            tenant_id=g.tenant_id,     # Aggregate knows about g
            user_id=g.user_id,         # Aggregate knows about request context
        ))
```

The aggregate now depends on the request context. It cannot be tested without setting up `g`. It conflates domain behavior (placing an order) with infrastructure plumbing (extracting tenant context).

**Fix:** Let enrichers handle `g` access. The aggregate's `raise_()` call passes only business data. Enrichers, which are explicitly registered as infrastructure hooks, read from `g`.

### Building One Monolithic Enricher

```
# fragment
# Anti-pattern: one enricher doing everything

@domain.event_enricher
def enrich_everything(event, aggregate):
    return {
        "tenant_id": getattr(g, "tenant_id", None),
        "user_id": getattr(g, "user_id", None),
        "request_id": getattr(g, "request_id", None),
        "ip_address": getattr(g, "ip_address", None),
        "feature_flags": get_all_feature_flags(),
        "deployment_version": os.environ.get("VERSION"),
        "region": os.environ.get("REGION"),
        "trace_id": extract_trace_id(),
        "session_id": getattr(g, "session_id", None),
    }
```

A single enricher that returns everything is harder to test, harder to compose, and harder to disable selectively. If feature flag evaluation fails, the entire enricher fails and the event is not appended.

**Fix:** Separate enrichers by concern. One for tenancy, one for audit, one for feature flags, one for tracing. Each can be tested, enabled, or disabled independently.

### Performing I/O in Enrichers

```
# fragment
# Anti-pattern: database call inside an enricher

@domain.event_enricher
def enrich_with_tenant_name(event, aggregate):
    # This runs for EVERY event raised
    tenant = TenantRepository.get(g.tenant_id)
    return {"tenant_name": tenant.name}
```

Enrichers run synchronously inside `raise_()`. A database call in an enricher means every `raise_()` incurs a round-trip. If the database is slow or unavailable, event raising fails.

**Fix:** Keep enrichers fast. Read only from in-memory context (`g`, environment variables, cached values). If you need data from a database, load it once per request in middleware and store it in `g`.

______________________________________________________________________

## Summary

| Aspect                 | Payload Fields                               | Message Enrichment                         |
| ---------------------- | -------------------------------------------- | ------------------------------------------ |
| Where metadata lives   | Mixed into event/command fields              | Separate in `metadata.extensions`          |
| Domain model impact    | Polluted with infrastructure                 | Clean business-only fields                 |
| Registration           | Per-event, per-command                       | Once per domain, applies globally          |
| Adding new context     | Update every event class and `raise_()` call | Register one enricher                      |
| Testing business logic | Must construct infrastructure fields         | Enrichers produce `None`; irrelevant       |
| Downstream access      | `event.tenant_id`                            | `message.metadata.extensions["tenant_id"]` |
| Persistence            | Event payload (business schema)              | Extensions dict (infrastructure schema)    |
| Serialization          | Survives round-trips                         | Survives round-trips                       |

Event and command payloads carry business facts. Operational context (tenancy, audit, tracing, feature flags) belongs in `metadata.extensions`, injected automatically by enrichers that read from ambient context. The domain model never knows, and never needs to know, about the infrastructure.

______________________________________________________________________

Related reading

**Patterns:**

- [Message Tracing](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Correlation and causation IDs for traceability.
- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Enriching external events during translation.

**Guides:**

- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How events are raised and enriched.
- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Trace the messages of one business operation.
