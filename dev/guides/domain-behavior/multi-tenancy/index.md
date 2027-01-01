# Isolate Tenants by Row

DDD CQRS ES

In row-level multi-tenancy, all tenants share the same tables and each row stores its `tenant_id`. You set the tenant once per request, and Protean carries it to every async handler of an event or a command. A subscriber to a broker stream does not receive it. See [Multi-Tenancy in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/multi-tenancy/index.md) for the reasons, the anti-patterns, and the other isolation strategies.

______________________________________________________________________

## Set the tenant in middleware

Every request arrives with a tenant identifier, from an auth token, a request header, a subdomain, or an API key. Extract it early and store it in `g`:

```
# middleware.py

from protean.utils.globals import g


def decode_tenant_from_token(token: str) -> str | None:
    # Stand-in for real token verification: the token is "<tenant>:<user>".
    tenant, _, _ = token.removeprefix("Bearer ").partition(":")
    return tenant or None


def decode_user_from_token(token: str) -> str | None:
    _, _, user = token.removeprefix("Bearer ").partition(":")
    return user or None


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

`g` exists only inside a domain context, so `TenantMiddleware` must run inside Protean's `DomainContextMiddleware`, which pushes a domain context for each request. You add both to the app after you define the domain.

## Register enrichers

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

## Add the middleware to the app

Starlette runs the middleware added last first, so add `TenantMiddleware` before `DomainContextMiddleware`:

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

The endpoint reads `g.tenant_id` and stores it on the new order. The next section defines `Order`.

## Store the tenant on aggregates

The `tenant_id` field on aggregates is a **domain modeling decision**. It's how you ensure data belongs to the right tenant:

```
from protean.fields import auto

type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    product_id: str | None = None
    quantity: int = 1
    total: float | None = None


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    tenant_id: str
    customer_id: str
    product_id: str | None = None
    quantity: int = 1
    status: str = "draft"
    total: float = 0.0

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

`place()` does not mention tenants. The tenant enricher writes the tenant ID into `metadata.extensions`. The aggregate's `tenant_id` field is for storage and query filtering. Set it once when you create the aggregate, and never change it in a business method.

## Filter queries by tenant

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

## Read the tenant in async handlers

When the server processes async events, it propagates `metadata.extensions` into `g` automatically. Handlers see the same `g.tenant_id` that was present in the original request:

```
from protean import handle


class Inventory(Aggregate):
    tenant_id: str
    product_id: str
    available: int = 0
    reserved: int = 0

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

A handler can also read the extensions directly from the message:

```
def tenant_of_current_message():
    return g.message_in_context.metadata.extensions.get("tenant_id")
```

Both approaches work. Using `g.tenant_id` is cleaner when you only need one value. Using `g.message_in_context.metadata.extensions` is useful when you need to inspect the full set of enriched metadata.

______________________________________________________________________

## Follow a request end to end

This is the complete lifecycle of an order placed for the tenant `acme`, in an application that places orders with a `PlaceOrder` command:

1. **The HTTP request arrives:** `TenantMiddleware` extracts the tenant from the auth token and stores `g.tenant_id = "acme"`.
1. **The endpoint calls `domain.process(PlaceOrder(...))`:** The command enricher sets the extensions to `{"tenant_id": "acme"}`. Protean writes the command to the event store with the extensions, and invokes the command handler synchronously or asynchronously.
1. **The command handler creates `Order(tenant_id="acme", ...)`:** `order.place()` raises `OrderPlaced`. The event enricher sets the extensions to `{"tenant_id": "acme"}`, and the aggregate holds the event in `_events`.
1. **The Unit of Work commits:** Protean saves the order with its `tenant_id` column, writes the events to the event store with the extensions in their metadata, and creates the outbox records when the domain has an outbox.
1. **The server picks up `OrderPlaced` from the event store:** It reads `{"tenant_id": "acme"}` from `metadata.extensions` and creates `domain_context(tenant_id="acme")`. Inside the handler, `g.tenant_id` is `"acme"`.
1. **`InventoryEventHandler` runs:** It reads `g.tenant_id`, queries the repository with the `tenant_id` filter, and updates the inventory of the correct tenant.

______________________________________________________________________

## Test with a tenant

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

To test an async handler, raise the event under a tenant context, build a message from it, and hand the message to the engine. The message carries the tenant in `metadata.extensions`, and the engine restores it into `g` before the handler runs:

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
