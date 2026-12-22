# Multi-Tenancy in Event-Driven Systems

CQRS Event Sourcing DDD

## The Problem

Multi-tenant SaaS applications serve many customers from a single deployment. Every request, every command, every event, and every query must be scoped to a tenant. Miss one filter and you have a data leak. Forget to propagate tenant context through an async pipeline and a background handler runs without a tenant, unable to tell which tenant's data it should touch.

In a traditional request-response application, tenant isolation is relatively straightforward: extract the tenant from the auth token, add a WHERE clause to every query, done. But event-driven architectures introduce a new challenge: **the request context is gone by the time async handlers process the event.**

Consider the flow:

```
1. HTTP request arrives with tenant_id="acme"
2. Command handler creates an Order, raises OrderPlaced
3. UoW commits, event written to event store
4. Response sent, request context destroyed
   ...
5. Server picks up OrderPlaced from event store
6. Event handler runs -- but what is the tenant?
```

Between steps 4 and 5, the original request context (and its tenant identity) no longer exists. The event handler needs to know which tenant the order belongs to, but the event payload should not carry infrastructure concerns like tenant IDs. That would pollute the domain model.

**Tenant context is a cross-cutting infrastructure concern. It must stay available from synchronous request handling through asynchronous event processing, and it must stay out of the domain model.**

There are three classic approaches to multi-tenant data isolation:

| Strategy                | How It Works                                                 | Isolation | Complexity |
| ----------------------- | ------------------------------------------------------------ | --------- | ---------- |
| **Row-level**           | All tenants share tables; every row has a `tenant_id` column | Lowest    | Lowest     |
| **Schema-per-tenant**   | Each tenant gets a separate database schema (PostgreSQL)     | Medium    | Medium     |
| **Database-per-tenant** | Each tenant gets a separate database instance                | Highest   | Highest    |

**Row-level isolation** is the natural fit for Protean today. It works with every adapter (memory, SQLAlchemy, Elasticsearch), requires no infrastructure changes, and scales to thousands of tenants. The `tenant_id` is a regular field on your aggregates. Protean's existing primitives (`g`, enrichers, `metadata.extensions`) propagate the tenant context end-to-end.

Schema-per-tenant and database-per-tenant are covered [later in this document](#beyond-row-level-schema-per-tenant) as future directions.

______________________________________________________________________

## The Pattern

Row-level multi-tenancy in Protean uses four existing primitives wired together:

1. **`g` (global context)** stores the tenant ID for the duration of a request.
1. **Enrichers** automatically inject `g.tenant_id` into every event and command's `metadata.extensions`.
1. **The server** propagates `metadata.extensions` back into `g` when processing async messages. Restoring the tenant context that was lost between request and handler.
1. **Aggregates** carry `tenant_id` as a regular domain field for query filtering and data integrity.

```
Request Phase                        Async Processing Phase
┌──────────────┐                     ┌──────────────────────┐
│ Middleware    │                     │ Server Engine        │
│  g.tenant_id │                     │  reads extensions    │
│  = "acme"    │                     │  from stored event   │
└──────┬───────┘                     └──────────┬───────────┘
       │                                        │
       ▼                                        ▼
┌──────────────┐                     ┌──────────────────────┐
│ Enricher     │                     │ domain_context(      │
│  extensions: │                     │   tenant_id="acme"   │
│  tenant_id   │ ──── event ──────►  │ )                    │
│  = "acme"    │     store           │                      │
└──────────────┘                     │ g.tenant_id = "acme" │
                                     └──────────┬───────────┘
                                                │
                                                ▼
                                     ┌──────────────────────┐
                                     │ Event Handler        │
                                     │  g.tenant_id         │
                                     │  = "acme" ✓          │
                                     └──────────────────────┘
```

As a result, the enrichers and the server carry tenant context from the original HTTP request, through the event store, to every async handler. No handler has to extract it manually.

______________________________________________________________________

## Applying the Pattern

### Step 1: Set Tenant Context in Middleware

Every request arrives with a tenant identifier, from an auth token, a request header, a subdomain, or an API key. Extract it early and store it in `g`:

```
# middleware.py

from protean.utils.globals import g


class TenantMiddleware:
    """Extract tenant_id from the auth token and store it in g."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            token = headers.get(b"authorization", b"").decode()

            g.tenant_id = decode_tenant_from_token(token)
            g.user_id = decode_user_from_token(token)

        await self.app(scope, receive, send)
```

From this point forward, any code running in this request can access `g.tenant_id`.

`g` exists only inside a domain context, so `TenantMiddleware` must run inside Protean's `DomainContextMiddleware`, which pushes a domain context for each request. You wire both into the app after defining the domain in Step 2.

### Step 2: Register Enrichers

Enrichers automatically inject `g.tenant_id` into every event and command's `metadata.extensions`. Register them during domain setup:

```
# domain.py

from protean import Aggregate, Domain, Event, EventHandler
from protean.utils.globals import g

domain = Domain(name="SaasApp")


@domain.event_enricher
def enrich_event_with_tenant(event, aggregate):
    return {"tenant_id": getattr(g, "tenant_id", None)}


@domain.command_enricher
def enrich_command_with_tenant(command):
    return {"tenant_id": getattr(g, "tenant_id", None)}
```

Now every event raised by any aggregate automatically carries `tenant_id` in its metadata, without the aggregate knowing about tenants.

Then add both middlewares to the FastAPI app. Starlette runs the middleware added last first, so add `TenantMiddleware` before `DomainContextMiddleware`:

```
# fragment
# main.py

from fastapi import FastAPI

from protean import current_domain
from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()

# The middleware added last runs first, so DomainContextMiddleware pushes
# the domain context before TenantMiddleware writes to g.
app.add_middleware(TenantMiddleware)
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


@app.post("/orders")
async def place_order(customer_id: str, product_id: str, quantity: int = 1):
    order = Order(
        tenant_id=g.tenant_id,
        customer_id=customer_id,
        product_id=product_id,
        quantity=quantity,
    )
    order.place()
    current_domain.repository_for(Order).add(order)
    return {"order_id": order.order_id, "tenant_id": order.tenant_id}
```

The endpoint reads `g.tenant_id` and stores it on the new order. `Order` is defined in Step 3.

### Step 3: Model Tenant ID on Aggregates

The `tenant_id` field on aggregates is a **domain modeling decision**. It's how you ensure data belongs to the right tenant:

```
from protean.fields import Auto, Float, Identifier, Integer, String


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    product_id = Identifier()
    quantity = Integer(default=1)
    total = Float()


class Order(Aggregate):
    order_id = Auto(identifier=True)
    tenant_id = String(required=True)
    customer_id = Identifier(required=True)
    product_id = Identifier()
    quantity = Integer(default=1)
    status = String(default="draft")
    total = Float(default=0.0)

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                product_id=self.product_id,
                quantity=self.quantity,
                total=self.total,
            )
        )
```

Notice: `place()` does not mention tenants. The tenant enricher writes the tenant ID into `metadata.extensions`. The aggregate's `tenant_id` field is for storage and query filtering, set once when the aggregate is created, never touched by business methods.

### Step 4: Filter Queries by Tenant

Every repository query should include the tenant filter. This is the developer's responsibility. Protean does not auto-inject query filters. `find_by` takes field values as keyword arguments. `find` takes a `Q` expression:

```
# In a command handler or application service

from protean.utils.query import Q


def get_order(order_id):
    repo = current_domain.repository_for(Order)

    # Always filter by tenant
    return repo.find_by(order_id=order_id, tenant_id=g.tenant_id)


def placed_orders():
    repo = current_domain.repository_for(Order)

    # For listing
    return repo.find(Q(tenant_id=g.tenant_id, status="placed"))
```

No automatic query scoping

Protean does not automatically add `tenant_id` filters to queries. Every repository call must explicitly include the tenant filter. This is a conscious design choice. Automatic scoping hides behavior and makes debugging harder. The developer is responsible for correct filtering.

If you want a convenience wrapper, create a base class or helper. The helper below returns a query that is already filtered to the current tenant, so callers can add more filters, such as `tenant_query(Order).filter(status="placed").all()`:

```
def tenant_query(aggregate_cls):
    """Return a query pre-filtered to the current tenant."""
    repo = current_domain.repository_for(aggregate_cls)
    return repo.query.filter(tenant_id=g.tenant_id)
```

### Step 5: Access Tenant in Async Handlers

When the server processes async events, it propagates `metadata.extensions` into `g` automatically. Handlers see the same `g.tenant_id` that was present in the original request:

```
from protean import handle


class Inventory(Aggregate):
    tenant_id = String(required=True)
    product_id = Identifier(required=True)
    available = Integer(default=0)
    reserved = Integer(default=0)

    def reserve(self, order_id, quantity):
        self.available -= quantity
        self.reserved += quantity


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="saasapp::order",
):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # g.tenant_id is restored from metadata.extensions
        tenant_id = g.tenant_id

        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(
            product_id=event.product_id,
            tenant_id=tenant_id,
        )
        inventory.reserve(event.order_id, event.quantity)
        repo.add(inventory)
```

You can also access extensions directly from the message:

```
# fragment
tenant_id = g.message_in_context.metadata.extensions.get("tenant_id")
```

Both approaches work. Using `g.tenant_id` is cleaner when you only need one value. Using `g.message_in_context.metadata.extensions` is useful when you need to inspect the full set of enriched metadata.

______________________________________________________________________

## End-to-End Flow

Here is the complete lifecycle for a multi-tenant order placement:

```
1. HTTP Request arrives
   ├── TenantMiddleware extracts tenant_id from auth token
   └── Stores g.tenant_id = "acme"

2. API endpoint calls domain.process(PlaceOrder(...))
   ├── Command enricher runs → extensions: {"tenant_id": "acme"}
   ├── Command written to event store with extensions
   └── Command handler invoked (sync or async)

3. Command handler creates Order(tenant_id="acme", ...)
   ├── order.place() raises OrderPlaced
   ├── Event enricher runs → extensions: {"tenant_id": "acme"}
   └── Event stored in aggregate._events

4. UoW commits
   ├── Order persisted with tenant_id column
   ├── Events written to event store (with extensions in metadata)
   └── Outbox records created

5. Server picks up OrderPlaced from event store
   ├── Reads metadata.extensions: {"tenant_id": "acme"}
   ├── Creates domain_context(tenant_id="acme")
   ├── g.tenant_id is now "acme" inside handler
   └── Event handler runs with full tenant context

6. Event handler (e.g., InventoryEventHandler)
   ├── Reads g.tenant_id → "acme"
   ├── Queries repo with tenant_id filter
   └── Updates inventory for the correct tenant
```

______________________________________________________________________

## Testing

Because enrichers read from `g`, tests that need tenant context must set it up. Tests that only care about business logic can ignore tenants. Without a tenant in `g`, enrichers produce `None` values, which do no harm:

```
class TestOrderPlacement:
    def test_business_logic_without_tenant(self, test_domain):
        """Business logic works without tenant context."""
        order = Order(
            tenant_id="test-tenant",
            customer_id="cust-1",
            total=99.99,
        )
        order.place()
        assert order.status == "placed"

    def test_enrichment_with_tenant_context(self, test_domain):
        """Enrichers populate extensions when g.tenant_id is set."""
        g.tenant_id = "acme-corp"

        order = Order(
            tenant_id="acme-corp",
            customer_id="cust-1",
            total=99.99,
        )
        order.place()

        event = order._events[0]
        assert event._metadata.extensions["tenant_id"] == "acme-corp"
        # Business payload is clean
        assert not hasattr(event, "tenant_id")
```

For testing async handlers with tenant context, raise the event under a tenant context, build a message from it, and hand the message to the engine. The message carries the tenant in `metadata.extensions`, and the engine restores it into `g` before the handler runs:

```
import pytest

from protean.server import Engine
from protean.utils.eventing import Message


@pytest.mark.asyncio
async def test_handler_sees_tenant_from_extensions(test_domain):
    """Event handler receives tenant context from metadata.extensions."""
    repo = test_domain.repository_for(Inventory)
    repo.add(Inventory(tenant_id="acme-corp", product_id="sku-1", available=10))

    # Raise the event under a tenant, so the enricher records it
    with test_domain.domain_context(tenant_id="acme-corp"):
        order = Order(
            tenant_id="acme-corp",
            customer_id="cust-1",
            product_id="sku-1",
            quantity=2,
        )
        order.place()
    message = Message.from_domain_object(order._events[0])

    engine = Engine(domain=test_domain, test_mode=True)
    await engine.handle_message(InventoryEventHandler, message)

    # The handler found the stock through g.tenant_id
    inventory = repo.find_by(product_id="sku-1", tenant_id="acme-corp")
    assert inventory.reserved == 2
```

______________________________________________________________________

## Anti-Patterns

### Putting Tenant ID in Every Event Payload

```
# fragment
# Anti-pattern: tenant_id in the event's business fields
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    tenant_id = String(required=True)  # Infrastructure concern
    total = Float()
```

Every event class repeats `tenant_id`. Every `raise_()` call must populate it. The event's schema mixes business facts with infrastructure plumbing.

**Fix:** Use enrichers. Tenant ID belongs in `metadata.extensions`, not in the event payload.

### Forgetting Tenant Filters on Queries

```
# fragment
# Anti-pattern: no tenant filter → cross-tenant data leak
order = repo.get(order_id)
```

This returns the order regardless of which tenant it belongs to. In a multi-tenant system, every query must include the tenant scope.

**Fix:** Always filter by tenant:

```
# fragment
order = repo.find_by(order_id=order_id, tenant_id=g.tenant_id)
```

### Accessing g.tenant_id Inside Aggregate Methods

```
# fragment
# Anti-pattern: aggregate knows about request context
class Order(Aggregate):
    def place(self):
        if g.tenant_id != self.tenant_id:
            # AuthorizationError is an application-defined exception
            raise AuthorizationError("Wrong tenant")
        ...
```

The aggregate now depends on `g`, making it untestable without request context and coupling domain logic to infrastructure.

**Fix:** Perform authorization checks in the handler or middleware, before calling aggregate methods. The aggregate trusts that it was loaded correctly.

______________________________________________________________________

## Beyond Row-Level: Schema-Per-Tenant

Future Direction

Schema-per-tenant requires adapter-level features that are not yet built in Protean. This section describes the strategy and what support would look like. Track progress at [GitHub issue #382](https://github.com/proteanhq/protean/issues/382).

In schema-per-tenant isolation, all tenants share the same PostgreSQL database but each tenant's tables live in a separate schema. This provides stronger isolation than row-level. A misconfigured query cannot accidentally read another tenant's data because the schemas are physically separate.

### How It Works

PostgreSQL schemas are namespaces within a database. By setting `search_path` on a connection, all queries automatically target the correct tenant's tables:

```
SET search_path TO tenant_acme, public;
-- Now "SELECT * FROM orders" reads from tenant_acme.orders
```

### What Protean Provides Today

The SQLAlchemy provider already supports a `schema` parameter in configuration:

```
[databases.default]
provider = "postgresql"
database_uri = "postgresql://localhost/saas_app"
schema = "public"  # Currently static
```

This sets the `MetaData(schema=...)` on the SQLAlchemy engine. But the schema is fixed at provider initialization time. It cannot change per request.

### What Would Need to Change

To support schema-per-tenant, Protean would need:

1. **A provider pool** that lazily creates and caches one provider instance per tenant schema. Today, providers are created once at `domain.init()` and bound to a single schema/engine.
1. **A tenant resolver** that maps `g.tenant_id` to a schema name (or creates the schema on first access for new tenants).
1. **Schema lifecycle management**: Creating schemas for new tenants, running migrations per schema, and cleaning up deprovisioned tenants.

### Conceptual Configuration

```
[databases.default]
provider = "postgresql"
database_uri = "postgresql://localhost/saas_app"

[databases.default.multitenancy]
strategy = "schema"
schema_prefix = "tenant_"  # tenant_acme, tenant_globex, etc.
```

### When to Choose Schema-Per-Tenant

- Regulated industries that require demonstrable data isolation
- Moderate tenant count (tens to low hundreds)
- Need stronger isolation than row-level but not full database separation
- PostgreSQL is the primary database

______________________________________________________________________

## Beyond Row-Level: Database-Per-Tenant

Future Direction

Database-per-tenant requires adapter-level features that are not yet built in Protean. This section describes the strategy and what support would look like. Track progress at [GitHub issue #382](https://github.com/proteanhq/protean/issues/382).

In database-per-tenant isolation, each tenant gets their own database instance (or at least their own logical database). This provides the strongest isolation -- separate connections, separate credentials, separate backup schedules.

### How It Works

Each tenant maps to a different connection URI. The application must route requests to the correct database based on the tenant:

```
tenant "acme"   → postgresql://db-acme.internal/acme_db
tenant "globex" → postgresql://db-globex.internal/globex_db
```

### What Would Need to Change

Database-per-tenant has the same fundamental gap as schema-per-tenant: Protean's providers are created once at `domain.init()` with a fixed connection URI. To support this strategy, Protean would need:

1. **A `MultiTenantProviderProxy`** that wraps the provider interface and routes `get_session()` calls to tenant-specific provider instances.
1. **Lazy provider creation** with connection pooling per tenant. Creating a SQLAlchemy engine per tenant is expensive. The proxy would cache and manage the lifecycle of these engines.
1. **A tenant database resolver**: A callable that maps `g.tenant_id` to a connection URI. This is always application-specific.

### Conceptual Configuration

```
[databases.default]
provider = "postgresql"
# No database_uri here -- resolved dynamically

[databases.default.multitenancy]
strategy = "database"
resolver = "myapp.tenancy.resolve_database_uri"
pool_size_per_tenant = 2
max_tenants_cached = 100
```

### When to Choose Database-Per-Tenant

- Compliance requirements mandate physical data separation
- Tenants have wildly different scale (dedicated resources per tenant)
- Per-tenant backup and restore is a requirement
- Small number of high-value tenants (enterprise B2B)

______________________________________________________________________

## Choosing a Strategy

| Dimension                | Row-Level                           | Schema-Per-Tenant                | Database-Per-Tenant                 |
| ------------------------ | ----------------------------------- | -------------------------------- | ----------------------------------- |
| **Data isolation**       | Logical (application-enforced)      | Physical (schema boundary)       | Physical (database boundary)        |
| **Protean support**      | Full (available today)              | Future (adapter-level)           | Future (adapter-level)              |
| **Tenant count**         | Thousands+                          | Tens to hundreds                 | Tens                                |
| **Operational cost**     | Lowest                              | Medium                           | Highest                             |
| **Migration complexity** | One set of migrations               | Per-schema migrations            | Per-database migrations             |
| **Query risk**           | Missing filter → data leak          | Wrong schema → empty results     | Wrong connection → connection error |
| **Cross-tenant queries** | Easy (same tables)                  | Possible (schema-qualified)      | Hard (cross-database joins)         |
| **Compliance**           | May not satisfy strict requirements | Satisfies most regulations       | Satisfies all requirements          |
| **Noisy neighbor**       | Shared resources                    | Shared database, separate tables | Fully isolated                      |

**Start with row-level isolation.** It works today, scales well, and covers the vast majority of SaaS applications. Move to schema-per-tenant or database-per-tenant only when compliance, isolation, or operational requirements demand it.

______________________________________________________________________

## Summary

| Aspect                            | How Protean Handles It                                         |
| --------------------------------- | -------------------------------------------------------------- |
| Store tenant context              | `g.tenant_id` via middleware                                   |
| Propagate through events/commands | Enrichers → `metadata.extensions`                              |
| Restore in async handlers         | Server propagates extensions back to `g`                       |
| Data isolation                    | `tenant_id` field on aggregates, explicit query filters        |
| Domain model purity               | Business payload clean; tenant in extensions                   |
| Testing                           | Set `g.tenant_id` in test; enrichers produce `None` without it |

Tenant identity is a cross-cutting concern. Messages carry it in `metadata.extensions` and never in event payloads. Enrichers inject it automatically from ambient context. The server restores it during async processing. The domain model carries `tenant_id` as a field for data integrity, but domain logic never reaches into `g` itself.

______________________________________________________________________

Related reading

**Patterns:**

- [Message Enrichment](https://docs.proteanhq.com/dev/patterns/message-enrichment/index.md): The enricher mechanism that powers tenant context propagation.
- [Message Tracing](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Correlation and causation IDs for end-to-end traceability.

**Guides:**

- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): Setting up enrichers step by step.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How events are raised and enriched.
