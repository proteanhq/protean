# FastAPI Integration

Protean provides integration utilities for [FastAPI](https://fastapi.tiangolo.com/) applications. These utilities are in the `protean.integrations.fastapi` package and cover two concerns:

1. **Domain context middleware**: Automatically push the correct Protean domain context per HTTP request.
1. **Exception handlers**: Map Protean domain exceptions to standard HTTP error responses.

______________________________________________________________________

## Domain context middleware

Every Protean operation needs an active domain context. In a FastAPI application, each HTTP request should run inside the context of the domain it belongs to. `DomainContextMiddleware` pushes that domain context for you by matching the request URL path to a `Domain` instance.

### Basic setup

```
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi import DomainContextMiddleware

identity_domain = Domain(name="Identity")
```

```
catalogue_domain = Domain(name="Catalogue")
```

```
# fragment
app = FastAPI()

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
    },
)
```

With this configuration:

- Requests to `/customers/...` run inside `identity_domain.domain_context()`
- Requests to `/products/...` run inside `catalogue_domain.domain_context()`
- Requests that don't match any prefix (e.g. `/health`) pass through without a domain context, suitable for health checks, docs, and static assets.

### Longest-prefix matching

When multiple prefixes overlap, the longest match wins:

```
core_domain = Domain(name="Core")
```

```
v2_domain = Domain(name="V2")
```

```
# fragment
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/api": core_domain,
        "/api/v2": v2_domain,
    },
)
```

A request to `/api/v2/items` matches `/api/v2` (the longer prefix) and uses `v2_domain`. A request to `/api/v1/items` matches `/api` and uses `core_domain`.

### Custom resolver

For more advanced routing logic (e.g. tenant-based, header-based, or database-driven resolution), provide a `resolver` callable instead of a static map:

```
# fragment
from protean.domain import Domain


def resolve_domain(path: str) -> Domain | None:
    """Route /tenant-a/* and /tenant-b/* to separate domains."""
    if path.startswith("/tenant-a"):
        return tenant_a_domain
    if path.startswith("/tenant-b"):
        return tenant_b_domain
    return None  # No domain context for other paths


app.add_middleware(
    DomainContextMiddleware,
    resolver=resolve_domain,
)
```

When a resolver is provided, `route_domain_map` is ignored. Returning `None` from the resolver means the request proceeds without a domain context.

### Single-domain applications

For applications with only one domain, you can map the root prefix:

```
# fragment
my_domain = Domain(name="Shop")

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": my_domain},
)
```

### Correlation ID header

The middleware automatically extracts `X-Correlation-ID` (falling back to `X-Request-ID`) from incoming request headers and makes it available as the default correlation ID for command processing. The response always includes an `X-Correlation-ID` header reflecting the ID that was used, from the request header, an explicit `domain.process()` parameter, or an auto-generated UUID.

This means no manual header extraction is needed in your endpoints:

```
# fragment
@app.post("/orders")
def place_order(payload: dict):
    # Correlation ID from X-Correlation-ID header is picked up automatically.
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}
```

For the full story on how correlation IDs propagate through commands, events, logging, and OTEL spans, see [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md).

### HTTP wide event logging

`DomainContextMiddleware` also emits one **wide event per HTTP request** on the `protean.access.http` logger. The event carries the request envelope, the commands dispatched during the request, the `request_id`, and the `correlation_id` shared with any domain-layer wide events. See the dedicated [HTTP wide events guide](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md) for configuration, enrichment, and tail sampling.

______________________________________________________________________

## Exception handlers

`register_exception_handlers` maps Protean domain exceptions to appropriate HTTP status codes so that your endpoint code can raise domain exceptions directly without manual try/except blocks.

### Setup

```
from fastapi import FastAPI

from protean.integrations.fastapi import register_exception_handlers

app = FastAPI()
register_exception_handlers(app)
```

### Exception mapping

| Protean exception       | HTTP status | Response body             |
| ----------------------- | ----------- | ------------------------- |
| `ValidationError`       | 400         | `{"error": exc.messages}` |
| `InvalidDataError`      | 400         | `{"error": exc.messages}` |
| `ValueError`            | 400         | `{"error": "<message>"}`  |
| `ObjectNotFoundError`   | 404         | `{"error": "<message>"}`  |
| `InvalidStateError`     | 409         | `{"error": "<message>"}`  |
| `InvalidOperationError` | 422         | `{"error": "<message>"}`  |

`register_exception_handlers` registers no handler for `ExpectedVersionError`, so FastAPI returns 500 for it. To return 409, the application registers its own handler for `ExpectedVersionError`.

When the request runs inside `DomainContextMiddleware`, the body also carries the request's `correlation_id`, the same value the `X-Correlation-ID` response header holds.

### Example

```
from protean.exceptions import ObjectNotFoundError
from protean.utils.globals import current_domain

@app.get("/customers/{customer_id}")
def get_customer(customer_id: str):
    repo = current_domain.repository_for(Customer)
    customer = repo.get(customer_id)  # Raises ObjectNotFoundError → 404
    return {"id": customer.id, "name": customer.name}
```

______________________________________________________________________

## Putting it all together

A typical FastAPI application using both utilities:

```
from fastapi import FastAPI

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Identifier, String
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)
from protean.utils.globals import current_domain

domain = Domain(__file__, name="Ordering")


class Order(Aggregate):
    customer_id = Identifier(required=True)
    status = String(default="PLACED")


class PlaceOrder(Command, part_of=Order):
    customer_id = Identifier(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id)
        current_domain.repository_for(Order).add(order)


app = FastAPI()

# 1. Middleware: push domain context per request
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)

# 2. Exception handlers: map domain exceptions to HTTP responses
register_exception_handlers(app)
@app.post("/orders")
def place_order(payload: dict):
    # Correlation ID from X-Correlation-ID header is picked up automatically.
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}
```

The endpoints on this page are plain `def` functions. `domain.process()` is a blocking call, and FastAPI runs a `def` endpoint in its thread pool, so the call does not block the event loop. The domain context that the middleware pushes reaches the endpoint in that thread.

## Startup and shutdown lifecycle

FastAPI's [lifespan events](https://fastapi.tiangolo.com/advanced/events/) let you run setup and teardown logic that wraps the entire application lifetime. This is the recommended place to initialize domains and set up database schemas. On shutdown, the lifespan calls `domain.close()`, which releases the provider, broker, cache and event store connections and the domain's classes.

### Using the lifespan context manager

```
from contextlib import asynccontextmanager

from fastapi import FastAPI

from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize domain and prepare infrastructure
    domain.init()
    try:
        with domain.domain_context():
            domain.setup_database()
        yield
    finally:
        # Shutdown: release adapter connections, even if the app exits on an error
        domain.close()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
register_exception_handlers(app)
```

### What belongs in startup vs. middleware

| Concern                   | Where                         | Why                                                                                                                                  |
| ------------------------- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `domain.init()`           | Startup (lifespan)            | Traverses elements, resolves references, connects adapters, once per process                                                         |
| `domain.setup_database()` | Startup (lifespan)            | Creates tables and outbox, once per deployment                                                                                       |
| `domain.close()`          | Shutdown (lifespan `finally`) | Releases adapter connections and the domain's classes. Once `init()` has finished, runs even when the app exits through an exception |
| Domain context push/pop   | Middleware                    | Each request needs its own context for thread-local state                                                                            |
| Exception mapping         | App setup                     | Registered once at import time                                                                                                       |

### Multi-domain startup

When your application serves multiple bounded contexts, initialize each domain in the lifespan. On shutdown, the lifespan closes only the domains whose `init()` finished, in reverse order:

```
from protean import Aggregate, Domain
from protean.fields import String

identity_domain = Domain(name="Identity")


class Customer(Aggregate):
    name = String(required=True)
```

```
from protean import Aggregate, Domain
from protean.fields import String

catalogue_domain = Domain(name="Catalogue")


class Product(Aggregate):
    title = String(required=True)
```

```
# fragment
@asynccontextmanager
async def lifespan(app: FastAPI):
    initialized = []
    try:
        # Initialize all domains
        for d in [identity_domain, catalogue_domain]:
            d.init()
            initialized.append(d)
            with d.domain_context():
                d.setup_database()
        yield
    finally:
        # Shutdown: close only the domains whose init() finished, in reverse order
        for d in reversed(initialized):
            d.close()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
    },
)
```

### Simple single-domain apps

For simple applications where startup overhead isn't a concern, calling `domain.init()` at module level remains a valid approach:

```
# fragment
domain.init()  # Called once at import time

app = FastAPI()
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
```

This works well for small applications. Use the lifespan approach when you need database setup, graceful shutdown, or multiple domains.

______________________________________________________________________

## Other web frameworks

Protean's FastAPI integration provides middleware and exception handlers as conveniences, but the core mechanism (`domain.domain_context()`) works with any Python web framework. For Flask, Django, or other WSGI/ASGI frameworks, manually push the domain context in your request middleware:

```
# Flask example
from flask import Flask, g

app = Flask(__name__)


@app.before_request
def push_domain_context() -> None:
    ctx = domain.domain_context()
    ctx.push()
    g.domain_ctx = ctx


@app.teardown_request
def pop_domain_context(exc: Exception | None) -> None:
    if hasattr(g, "domain_ctx"):
        g.domain_ctx.pop(exc)
```

See [Activate Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/activate-domain/index.md) for details on domain context management.

______________________________________________________________________

## Next steps

- [Endpoint Tests](https://docs.proteanhq.com/dev/guides/fastapi/testing-endpoints/index.md): Test your FastAPI endpoints with full domain context
- [Compose a Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md): How the `Domain` object and domain contexts work
- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Define commands for state changes
- [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md): Configure databases, brokers, and other adapters
