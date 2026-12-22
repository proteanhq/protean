# Bridge the Eventual Consistency Gap in User Interfaces

## The Problem

In a CQRS architecture, writes and reads travel different paths. A user submits an order, and the command flows through an application service (or command handler) into the aggregate. The aggregate raises a domain event. A projector eventually processes that event and updates the projection. Only then does the read side reflect the new state.

In practice, the delay between command completion and projection update ranges from tens of milliseconds to several seconds. During that window, the user sees stale data. Consider this scenario:

```
1. Frontend sends POST /orders with order data
2. API calls OrderService.place_order() --> aggregate persisted, event raised
3. API returns HTTP 201 with order_id
4. Frontend navigates to GET /orders (the order list page)
5. The list is backed by an OrderSummary projection
6. The projector has not yet processed the OrderPlaced event
7. The new order does not appear in the list
```

The customer placed an order, received a success response, and cannot find it. They refresh, create a duplicate, or contact support. The application feels broken even though it is working as designed.

Teams encounter this gap and react in one of three ways, all problematic:

### Ignoring the gap

The team treats it as a non-issue: "The projection will catch up in a moment." But users do not know about eventual consistency. They expect the data they just submitted to appear immediately. When the team ignores the gap, users file support tickets, submit duplicate orders, and stop trusting the application.

### Adding `time.sleep()` hacks

```
# fragment
# Anti-pattern: sleeping and hoping
@app.post("/orders")
async def create_order(data: OrderData):
    service = OrderService()
    order = service.place_order(data.model_dump())

    # "Give the projector time to catch up"
    import time
    time.sleep(0.5)

    return {"order_id": order.order_id}
```

A fixed `time.sleep()` delay is fragile. Half a second is not enough under load, and two seconds is too slow for normal traffic. The sleep also blocks the API worker thread.

### Forcing synchronous processing everywhere

```
# Anti-pattern: disabling async processing in production
event_processing = "sync"
```

Synchronous processing eliminates the gap by running projectors inline during the commit, but it defeats the purpose of CQRS. Write latency includes every handler in the chain, and failures cascade back to the caller. Synchronous processing is valuable for **testing** but should not be the production strategy.

______________________________________________________________________

## The Pattern

There is no single solution because the gap's impact depends on context. A periodically refreshing dashboard tolerates seconds of staleness; an order confirmation page does not. Three strategies address the gap at different levels:

### 1. Optimistic UI (frontend strategy)

The frontend immediately displays the expected state after a successful command, without waiting for the read side. The next time the frontend fetches data from the read side, it either confirms the optimistic state or corrects it.

**Best for:** actions where the success response from the write side is sufficient to predict the read-side state. Order placement, status changes, profile updates.

**Not suitable for:** actions where the read-side result depends on server-side computation that the frontend cannot predict (e.g., pricing calculations, inventory checks that affect what is displayed).

### 2. Return write-side result (application service strategy)

The application service returns the aggregate's state directly from the `@use_case` method. The frontend uses this write-side result for the immediate display and falls back to projection reads for subsequent views.

**Best for:** single-entity views (order detail, profile page) where the API response after the write can carry the data the UI needs.

**Not suitable for:** list views or dashboards that aggregate data across multiple entities. The write side returns one aggregate; the list needs many.

### 3. Version polling (coordination strategy)

The write endpoint returns the aggregate's version alongside the entity data. The frontend passes this version to the read endpoint and polls it until the projection's version matches or exceeds the expected version, or until a timeout.

**Best for:** critical transitions where the UI must show the confirmed read-side state (e.g., payment confirmation page, shipping status).

**Not suitable for:** high-frequency actions where the polling overhead is disproportionate to the consistency requirement.

### Choosing a strategy

| Situation                                         | Strategy                 | Why                                                   |
| ------------------------------------------------- | ------------------------ | ----------------------------------------------------- |
| User navigates to a list after creating an item   | Optimistic UI            | Frontend inserts the new item locally                 |
| User sees a detail page after submitting a form   | Return write-side result | API response carries everything the detail page needs |
| User must see confirmed state (payment, shipping) | Version polling          | Guarantees the read side has caught up                |
| Dashboard with periodic refresh                   | None needed              | Natural refresh cycle absorbs the delay               |
| Internal admin tool, low traffic                  | Synchronous test mode    | Simplicity outweighs scalability                      |

______________________________________________________________________

## Applying the Pattern

The following examples use an e-commerce domain. First, the shared domain elements that all three strategies build on:

```
from datetime import UTC, datetime

from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Event,
    Projection,
    Projector,
    current_domain,
    handle,
)
from protean.core.application_service import use_case
from protean.fields import Auto, DateTime, Float, Identifier, Integer, String

domain = Domain(name="Shop")


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    customer_name = String(required=True)
    total = Float(required=True)
    item_count = Integer(required=True)
    placed_at = DateTime(required=True)
    version = Integer(required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id = Identifier(required=True)
    version = Integer(required=True)


class Order(Aggregate):
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    customer_name = String(required=True)
    total = Float(default=0.0)
    item_count = Integer(default=0)
    status = String(default="draft")
    placed_at = DateTime()

    def place(self) -> None:
        self.status = "placed"
        self.placed_at = datetime.now(UTC)
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_name=self.customer_name,
                total=self.total,
                item_count=self.item_count,
                placed_at=self.placed_at,
                # Saving an aggregate stored as state moves _version up by
                # one, so the event carries the version the order will have
                # once it is saved.
                version=self._version + 1,
            )
        )

    def confirm(self) -> None:
        self.status = "confirmed"
        self.raise_(OrderConfirmed(order_id=self.order_id, version=self._version + 1))


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    customer_name = String()
    total = Float()
    item_count = Integer()
    status = String()
    placed_at = DateTime()
    version = Integer()


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        repo = current_domain.repository_for(OrderSummary)
        repo.add(
            OrderSummary(
                order_id=event.order_id,
                customer_id=event.customer_id,
                customer_name=event.customer_name,
                total=event.total,
                item_count=event.item_count,
                status="placed",
                placed_at=event.placed_at,
                version=event.version,
            )
        )

    @handle(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        repo = current_domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.status = "confirmed"
        summary.version = event.version
        repo.add(summary)
```

______________________________________________________________________

### Strategy 1: Optimistic UI

The application service returns the aggregate after the write. The API forwards enough data for the frontend to display optimistically.

```
class OrderService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, order_data: dict) -> Order:
        order = Order(**order_data)
        order.place()
        repo = current_domain.repository_for(Order)
        repo.add(order)
        return order

    @use_case
    def confirm_order(self, order_id: str) -> Order:
        repo = current_domain.repository_for(Order)
        order = repo.get(order_id)
        order.confirm()
        repo.add(order)
        return order
```

The API endpoint returns the write-side data:

```
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from protean.exceptions import ObjectNotFoundError


class OrderData(BaseModel):
    customer_id: str
    customer_name: str
    total: float
    item_count: int


optimistic = APIRouter()


@optimistic.post("/orders", status_code=201)
def create_order(data: OrderData):
    service = OrderService()
    order = service.place_order(data.model_dump())

    # Return enough data for the frontend to display immediately
    return {
        "order_id": order.order_id,
        "customer_name": order.customer_name,
        "total": order.total,
        "status": order.status,
        "placed_at": order.placed_at.isoformat(),
    }
```

The frontend receives this response and inserts it directly into its local state (React state, Vuex store, Redux store) without waiting for a read-side fetch. On the next background refresh, the projection data replaces the optimistic entry. If the projection has not caught up yet, the optimistic data remains visible until it does.

The key insight: the frontend does not poll or wait. It uses the write-side response as the immediate truth and lets the projection catch up in the background.

When optimistic UI breaks down

Optimistic UI works when the frontend can predict the read-side state from the write-side response. It breaks down when:

- The projection includes data from other aggregates (e.g., a warehouse assignment computed by an event handler). The frontend cannot predict this.
- Server-side validation might reject the command after the API returns. If using async command processing, the command might fail downstream.
- Multiple users view the same list. Other users will not see the optimistic entry until the projection updates.

______________________________________________________________________

### Strategy 2: Return write-side result

When the UI navigates to a detail page after a write, the application service can return the aggregate's state directly. The frontend uses this for the initial render and switches to projection reads for subsequent loads. The `OrderService` from Strategy 1 already returns the saved aggregate.

The API layer provides two read paths: the POST response carries the write-side state (for the immediate post-write redirect), and the GET endpoint reads the projection (for normal reads):

```
write_side = APIRouter()


@write_side.post("/orders", status_code=201)
def place_and_return_order(data: OrderData):
    service = OrderService()
    order = service.place_order(data.model_dump())

    # Return the write-side state directly
    return {
        "order_id": order.order_id,
        "customer_name": order.customer_name,
        "total": order.total,
        "item_count": order.item_count,
        "status": order.status,
        "placed_at": order.placed_at.isoformat(),
    }


@write_side.get("/orders/{order_id}")
def get_order(order_id: str):
    """Normal read path -- from the projection."""
    try:
        summary = domain.view_for(OrderSummary).get(order_id)
    except ObjectNotFoundError:
        raise HTTPException(status_code=404) from None
    return summary.to_dict()
```

The frontend uses the POST response data for the initial detail page render and switches to the projection-backed GET endpoint for subsequent loads. This strategy is particularly effective because `@use_case` methods naturally return the aggregate, and the API layer passes it through.

Write-side reads are not free

Reading from the aggregate's repository means querying the write database. This is fine for the immediate post-write response (you just wrote to that database). But do not use write-side reads as a general replacement for projections. The write model is not optimized for read queries. It may lack the indexes, denormalization, or shaping that projections provide.

______________________________________________________________________

### Strategy 3: Version polling

For critical transitions where the user must see confirmed read-side state, return the aggregate's version from the write endpoint and have the frontend poll the read endpoint until the projection catches up.

The order carries its version through the events. `OrderPlaced` and `OrderConfirmed` hold the version the order has once the change is saved, and the projector stores it on `OrderSummary.version`.

The write endpoints return the saved order's `_version` as `version`. The read endpoint compares it with the version the projection stored:

```
polling = APIRouter()


@polling.post("/orders", status_code=201)
def place_order_with_version(data: OrderData):
    order = OrderService().place_order(data.model_dump())
    return {
        "order_id": order.order_id,
        "status": order.status,
        "version": order._version,
    }


@polling.post("/orders/{order_id}/confirm")
def confirm_order(order_id: str):
    order = OrderService().confirm_order(order_id)
    return {
        "order_id": order.order_id,
        "status": order.status,
        "version": order._version,
    }


@polling.get("/orders/{order_id}")
def get_order_at_version(order_id: str, min_version: int | None = None):
    """Read from projection, optionally waiting for a minimum version.

    If min_version is provided and the projection has not caught up,
    return 202 Accepted to signal the client to retry.
    """
    pending = JSONResponse(status_code=202, content={"status": "pending"})
    try:
        summary = domain.view_for(OrderSummary).get(order_id)
    except ObjectNotFoundError:
        if min_version is not None:
            # Projection has not created this record yet
            return pending
        raise HTTPException(status_code=404) from None

    if min_version is not None and summary.version < min_version:
        return pending

    return summary.to_dict()
```

The frontend takes `version` from the POST response, then polls the GET endpoint with `?min_version=N`. On each poll:

- **HTTP 200** means the projection has caught up, use the response body.
- **HTTP 202** means "not ready yet", wait with exponential backoff and retry.
- After a maximum number of attempts, fall back to the write-side data or show a "processing" indicator.

Version tracking in projections

Protean's aggregates carry `_version` automatically. For an aggregate stored as state, saving a change moves it up by one. An event-sourced aggregate moves `_version` up by one for each event it raises, so an operation that raises two events moves it up by two. A projection does not track `_version` for you. To use version polling, give the projection a `version` field. Fill the field in the projector from the version the events carry, as `OrderSummary` does above.

______________________________________________________________________

### Development and testing: synchronous mode

During development and testing, the eventual consistency gap is a nuisance that slows feedback cycles. Protean supports synchronous event processing that eliminates the gap entirely for non-production environments:

```
# domain.toml -- development/test configuration
event_processing = "sync"
```

Or in test fixtures:

```
import pytest

from protean.integrations.pytest import DomainFixture


@pytest.fixture
def sync_domain():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    with fixture.domain_context():
        yield domain
    fixture.teardown()
```

With synchronous processing, projectors run inline during the `UnitOfWork` commit. The projection is updated before the `@use_case` method returns, so there is no gap:

```
def test_order_appears_in_projection_immediately(sync_domain):
    # Arrange
    service = OrderService()

    # Act -- place the order (projector runs synchronously)
    order = service.place_order(
        {
            "customer_id": "cust-123",
            "customer_name": "Alice",
            "total": 99.99,
            "item_count": 3,
        }
    )

    # Assert -- projection is already updated
    view = sync_domain.view_for(OrderSummary)
    summary = view.get(order.order_id)
    assert summary.status == "placed"
    assert summary.total == 99.99
```

Synchronous processing is for development and testing only

In production, synchronous event processing means every projector and event handler runs inside the write transaction. A slow or failing handler blocks the API response and can cascade failures back to the caller. Use asynchronous processing in production and apply one of the three UI strategies described above.

______________________________________________________________________

## Anti-Patterns

### The `time.sleep()` bridge

```
# fragment
# Anti-pattern: arbitrary sleep hoping the projector catches up
@app.post("/orders")
async def create_order(data: OrderData):
    service = OrderService()
    order = service.place_order(data.model_dump())

    import time
    time.sleep(1)  # Hope for the best

    view = domain.view_for(OrderSummary)
    summary = view.get(order.order_id)
    return summary.to_dict()
```

Problems:

- **Unpredictable**: One second is enough under light load, not enough under heavy load, and wasteful when the projector finishes in 50ms.
- **Blocks the worker**: An async API worker sitting in `time.sleep()` is not serving other requests.
- **No feedback**: If the projector fails, the sleep completes and the subsequent `view.get()` raises `ObjectNotFoundError` with no explanation.

Use optimistic UI or version polling instead. Both provide deterministic behavior regardless of load.

### Forcing synchronous processing in production

```
# Anti-pattern: sync processing in production to avoid the gap
event_processing = "sync"
```

This eliminates the consistency gap but introduces worse problems:

- **Write latency includes all handlers**: The user waits for every projector and event handler to complete before seeing a response.
- **Handler failures cascade**: A bug in a projector causes the write to fail.
- **No backpressure isolation**: A slow analytics handler degrades the order placement endpoint.

### Ignoring the gap entirely

```
# fragment
# Anti-pattern: pretending the gap does not exist
@app.post("/orders", status_code=201)
def create_order(data: OrderData):
    service = OrderService()
    service.place_order(data.model_dump())
    return {"status": "created"}

# Frontend immediately fetches the order list
# New order may or may not appear
# User refreshes repeatedly, creates duplicates, contacts support
```

The gap exists by design. Ignoring it transfers the confusion to the user. During deployment, load spikes, or projector errors the delay will be noticeable. Plan for it.

### Read-your-writes via direct database queries

```
# fragment
# Anti-pattern: bypassing the projection to query the write database
@app.get("/orders")
def list_orders():
    repo = domain.repository_for(Order)
    orders = repo.query.all().items
    return [o.to_dict() for o in orders]
```

A direct query on the write database defeats the purpose of projections. The write model's table lacks the indexes, denormalization, and field shaping that projections provide. The direct query also couples read and write schemas together.

______________________________________________________________________

## Summary

| Aspect                              | Optimistic UI             | Return Write-Side Result  | Version Polling             |
| ----------------------------------- | ------------------------- | ------------------------- | --------------------------- |
| **Where it runs**                   | Frontend                  | Application service + API | Frontend + API              |
| **Consistency guarantee**           | Eventual (predicted)      | Immediate (write-side)    | Confirmed (read-side)       |
| **Latency**                         | Zero (no extra calls)     | Zero (data in response)   | Variable (polling)          |
| **Complexity**                      | Frontend state management | Minimal backend change    | Polling logic + timeout     |
| **Works for list views**            | Yes (local insert)        | No (single entity)        | Yes (with projection query) |
| **Works for detail views**          | Yes                       | Yes (best fit)            | Yes                         |
| **Handles server-side computation** | No                        | Partially                 | Yes                         |
| **Multiple users see same data**    | No (local only)           | No (caller only)          | Yes (projection is shared)  |
| **Best for**                        | Most common case          | Post-write redirects      | Critical confirmations      |

The strategies are not mutually exclusive. A typical application uses all three:

- **Optimistic UI** for most interactions (add to cart, update profile)
- **Return write-side result** for post-write detail pages (order confirmation)
- **Version polling** for critical state transitions (payment confirmation, shipping status)

When projections update asynchronously, the gap between write and read is by design. It enables independent scaling, failure isolation, and read-side optimization. Bridge the gap in the UI layer with explicit strategies. Do not hide it with sleeps, force synchronous processing, or pretend it does not exist.

______________________________________________________________________

Related reading

**Patterns:**

- [Design Projection Granularity](https://docs.proteanhq.com/dev/patterns/projection-granularity/index.md): Design projections around consumer needs.
- [Treat Projection Rebuilds as a Deployment Strategy](https://docs.proteanhq.com/dev/patterns/projection-rebuilds-as-deployment/index.md): Projection lifecycle management.

**Concepts:**

- [CQRS](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md): Separating read and write responsibilities.

**Guides:**

- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): Synchronous use cases returning results.
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Read-optimized views.
