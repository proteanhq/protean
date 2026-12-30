# Design Projection Granularity Around Consumer Needs

## The Problem

Developers new to CQRS face a fundamental design question: how many projections
should I create, and what should each one contain? The answer usually falls into
one of two extremes, both of which cause problems.

### Extreme 1: Mirror the aggregate

The most common first instinct is to create one projection per aggregate that
mirrors its structure:

```python
# fragment
# Anti-pattern: projection that mirrors the Order aggregate 1:1
class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str
    customer_name: str
    items: list[OrderItem] = field(default_factory=list)
    status: str = "draft"
    total: float = 0.0
    placed_at: datetime.datetime | None = None
    shipped_at: datetime.datetime | None = None


class OrderProjection(Projection):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    customer_name: str | None = None
    status: str | None = None
    total: float | None = None
    placed_at: datetime.datetime | None = None
    shipped_at: datetime.datetime | None = None
    # Where are the items? Need a separate projection for those,
    # plus a join to combine them. Same complexity as the write side.
```

This defeats the purpose of CQRS. The read model mirrors the write model, so
you get the same joins and complexity. The projection adds maintenance burden
without any benefit.

The symptoms:

- **API handlers still need joins**: The order list endpoint needs customer
  names, so it joins the order projection with a customer projection. The same
  join the write side would have needed.

- **Projectors are trivial copy machines**: Every projector copies fields from
  the event to the projection. No transformation, no denormalization, no
  value added.

- **No read-side optimization**: Queries against the projection are no faster
  than queries against the aggregate's table, because the data shape is
  identical.

### Extreme 2: One projection per endpoint

The opposite instinct is to create a perfectly denormalized projection for
every API endpoint or UI component:

```python
# fragment
# Anti-pattern: hyper-specific projections for every endpoint
class OrderListItem(Projection):       # For GET /orders
    order_id: str = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    total: float | None = None

class OrderDetail(Projection):         # For GET /orders/{id}
    order_id: str = auto(identifier=True)
    customer_name: str | None = None
    customer_email: str | None = None
    status: str | None = None
    total: float | None = None
    item_count: int | None = None
    shipped_at: datetime.datetime | None = None

class OrderForShipping(Projection):    # For the shipping dashboard
    order_id: str = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    tracking_number: str | None = None

# ... and a projector for each one, all listening to the same events
```

Now you have three projections and three projectors all maintaining overlapping
data from the same events. The consequences:

- **Maintenance explosion**: Every new event field must be propagated to every
  projection that needs it. Adding a `discount_amount` to `OrderPlaced` means
  updating four projectors.

- **Rebuild cost**: Rebuilding projections means replaying events through all
  four projectors. With millions of orders, this takes four times as long.

- **Staleness windows**: Each projection updates independently. During high
  load, the detail view's projector can lag. The list view might then show
  "shipped" while the detail view still shows "placed".

- **Schema proliferation**: The database accumulates tables that are 80%
  identical, wasting storage and complicating migrations.

The root cause of both extremes: **projections were designed around domain
entities (one per aggregate) or infrastructure concerns (one per endpoint),
when they should be designed around what consumers actually need**.

---

## The Pattern

Design each projection around a **consumer need** (a UI view, an API resource,
or a query pattern) not around a domain entity or an endpoint.

```
Wrong mental model:
  "I have an Order aggregate, so I need an Order projection."

Also wrong:
  "I have five endpoints that show orders, so I need five projections."

Right mental model:
  "What distinct read patterns do my consumers have? Each pattern
   gets one projection, shaped to serve it directly."
```

### The decision framework

For every screen, API resource, or query pattern, ask these questions:

1. **What data does the consumer need?** List the fields. If they span multiple
   aggregates, the projection should combine them. That is the whole point of a
   read model.

2. **How is the data accessed?** By primary key lookup? By filtered search with
   sorting? By key-value cache hit? This determines whether the projection is
   database-backed (needs queries) or cache-backed (needs fast key lookups).

3. **How volatile is the data?** If it changes every few seconds (dashboard
   counters, live status), consider a cache-backed projection. If it changes
   infrequently but needs complex queries (order history with filters), use
   database-backed.

4. **Does another projection already serve 80% of this need?** If two consumers
   need almost the same data, prefer one projection with a few optional fields
   over two separate projections. The API layer can select which fields to
   return.

### Rules of thumb

| Situation | Guidance |
|-----------|----------|
| Two views need the same data | One projection, two API endpoints |
| Two views share 80% of fields | One projection with optional fields |
| Two views need fundamentally different data | Two projections |
| Data is queried by filters and sorting | Database-backed (`database="default"`) |
| Data is looked up by ID for fast display | Cache-backed (`cache="default"`) |
| Data spans multiple aggregates | One cross-aggregate projection with multi-aggregate projector |
| Data mirrors the aggregate exactly | You probably don't need a projection at all |

---

## Applying the Pattern

The examples below share one domain. `Order` and `Customer` are the
write-side aggregates, and their events carry the data the projections need:

```python
--8<-- "patterns/projection-granularity/001/domain.py:model"
```

### Example 1: Cross-aggregate projection

An order summary page needs data from two aggregates: Order (status, total,
item count) and Customer (name, email). Instead of two projections joined at
read time, build one denormalized projection:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_summary"
```

The projector listens to events from multiple aggregates using
`stream_categories`:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_summary_projector"
```

!!! note "Cross-aggregate ordering"
    When a projector listens to multiple stream categories, `rebuild_projection()`
    merges events by `global_position` so that cross-aggregate events are replayed
    in the correct chronological order. This is critical for projections where
    event ordering across aggregates matters.

The key insight: the `OrderSummary` projection does not mirror any single
aggregate. It combines data from Order and Customer into the shape that the
consumer (the order list/detail page) needs. The projector handles events from
both aggregates, keeping the projection current as either side changes.

---

### Example 2: Cache-backed projection for a real-time dashboard

A warehouse dashboard shows live order counts by status. The data changes
every few seconds as orders move through the pipeline. A database-backed
projection would add unnecessary I/O for data that is only ever looked up
by a single key:

```python
--8<-- "patterns/projection-granularity/001/domain.py:dashboard"
```

A cache-backed projection has no repository, so `repository_for()` raises an
error for it. The projector reads the cached record through `view_for()` and
writes it back through `cache_for()`:

```python
--8<-- "patterns/projection-granularity/001/domain.py:dashboard_projector"
```

The API layer reads from the cache via `ReadView`:

```python
--8<-- "patterns/projection-granularity/001/domain.py:dashboard_read"
```

!!! warning "Cache-backed limitations"
    Cache-backed projections only support `get()`, `count()`, and `exists()` on
    the `ReadView`. They do not support `query` or `find_by()` because cache
    stores are key-value backends. If you need filtered queries, use a
    database-backed projection.

---

### Example 3: Database-backed projection for searchable order history

A customer service tool needs to search orders by date range, status, and
customer name. This requires a database-backed projection:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_history"
```

The projector follows the same pattern as Example 1, listening to `order` and `customer`
stream categories, handling each event type to create or update the projection.
The key difference is in how consumers query it:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_history_queries"
```

Database-backed projections give you the full `ReadView`: `get()`,
`find_by()`, `count()`, `exists()`, and `view.query` with `filter()`,
`order_by()`, `limit()`, and `offset()`. This is what makes them the right
choice when the consumer needs to search, sort, or paginate. A query returns
at most 100 records unless you set a limit, so `customer_orders()` passes
`limit(None)` to get every order.

---

### Example 4: Shared projection serving two similar API endpoints

The order list page and the order detail page need almost the same data. The
detail page needs a few extra fields (tracking number, cancellation reason).
Instead of two projections, use one with optional fields:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_view"
```

The API layer selects which fields to expose:

```python
--8<-- "patterns/projection-granularity/001/domain.py:order_view_api"
```

This approach works because:

- **One projector** maintains one projection. Adding a field means updating one
  projector, not two.
- **One rebuild** replays events once, not twice.
- **Consistent staleness**: Both views are always at the same version of the
  data.
- **The API layer owns field selection**, which is its responsibility anyway.
  The projection owns the data shape; the API owns the response shape.

!!! tip "The 80% rule"
    When two consumers share 80% or more of their fields, prefer one projection
    with optional fields. When they share less than 50%, they probably represent
    genuinely different read patterns and deserve separate projections. The 50-80%
    range is a judgment call, lean toward fewer projections unless the optional
    fields are expensive to maintain.

---

### Example 5: Knowing when NOT to use a projection

Sometimes the right answer is to not create a projection at all. If the read
pattern matches the aggregate structure exactly and one aggregate holds all the
data, query the aggregate's repository directly:

```python
--8<-- "patterns/projection-granularity/001/domain.py:product"
```

Create a projection only when the read model needs a different shape from the
write model. A different shape comes from combining multiple aggregates,
precomputing derived data, or optimizing for a specific query pattern that the
aggregate's table does not support well.

---

## Anti-Patterns

### The carbon copy projection

```python
# fragment
# Anti-pattern: projection is a field-for-field copy of the aggregate
class Invoice(Aggregate):
    invoice_id: str = auto(identifier=True)
    customer_id: str
    amount: float
    status: str = "draft"
    issued_at: datetime.datetime | None = None
    due_at: datetime.datetime | None = None

class InvoiceProjection(Projection):
    invoice_id: str = auto(identifier=True)
    customer_id: str | None = None
    amount: float | None = None
    status: str | None = None
    issued_at: datetime.datetime | None = None
    due_at: datetime.datetime | None = None
    # Identical structure. What's the point?
```

If the projection mirrors the aggregate, you are maintaining two copies of the
same data with no benefit. Either add consumer-specific value (join in customer
name, precompute derived fields) or remove the projection entirely.

### The per-endpoint explosion

```python
# fragment
# Anti-pattern: separate projections for every slight variation
class InvoiceListView(Projection):       # list page
    invoice_id: str = auto(identifier=True)
    customer_name: str | None = None
    amount: float | None = None
    status: str | None = None

class InvoiceDetailView(Projection):     # detail page
    invoice_id: str = auto(identifier=True)
    customer_name: str | None = None
    customer_email: str | None = None
    amount: float | None = None
    status: str | None = None
    issued_at: datetime.datetime | None = None

class InvoiceForExport(Projection):      # CSV export
    invoice_id: str = auto(identifier=True)
    customer_name: str | None = None
    amount: float | None = None
    issued_at: datetime.datetime | None = None

# Three projections, three projectors, all overlapping.
```

These share most of their fields. Consolidate into one `InvoiceView` with
optional fields and let the API layer select what to return.

### The projector that queries aggregates

```python
# fragment
# Anti-pattern: projector loads aggregates to fill projection fields
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):

    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        # Event only has order_id -- must load the aggregate
        order = current_domain.repository_for(Order).get(event.order_id)
        customer = current_domain.repository_for(Customer).get(order.customer_id)

        repo = current_domain.repository_for(OrderSummary)
        repo.add(OrderSummary(
            order_id=order.order_id,
            customer_name=customer.name,  # Loaded from Customer aggregate
            total=order.total,
        ))
```

If the projector loads aggregates to get data, the events are too thin. Fix the
events first. They should carry enough context for the projector to work
independently. See [Design Events for
Consumers](design-events-for-consumers.md).

### The orphaned projection

A projection that no API endpoint or UI view actually reads. This happens when
endpoints are deleted or refactored but the projection and projector remain.
The projector keeps processing events, writing data that nobody reads. Audit
your projections periodically: if nothing calls `view_for()` or
`repository_for()` on a projection, remove it.

---

## Summary

| Aspect | Mirror-the-Aggregate | Per-Endpoint | Consumer-Oriented (Pattern) |
|--------|---------------------|--------------|----------------------------|
| Number of projections | One per aggregate | One per endpoint | One per distinct read pattern |
| Data shape | Same as write model | Hyper-specific | Shaped for consumer need |
| Cross-aggregate data | Requires joins | Fully denormalized | Denormalized where needed |
| Projector count | Low but useless | High and overlapping | Moderate and focused |
| Rebuild cost | Fast but pointless | Expensive (N projectors) | Proportional to real needs |
| Maintenance burden | Low (trivial copy) | High (N projectors per event) | Moderate |
| Field selection | Consumer must filter | Perfect fit | API layer selects fields |
| Staleness | N/A (same as write) | Multiple windows | One window per projection |

Design projections around consumer needs, not domain entities. Combine data
from multiple aggregates into the shape the consumer requires. Use cache-backed
projections for volatile key-value lookups and database-backed projections for
complex queries. When two consumers need similar data, prefer one projection
with optional fields over two separate ones.

---

!!! tip "Related reading"
    **Patterns:**

    - [Design Events for Consumers](design-events-for-consumers.md): Events carry enough context for projectors to act independently.
    - [Design Small Aggregates](design-small-aggregates.md): Small aggregates affect projection design.

    **Concepts:**

    - [Projections](../concepts/building-blocks/projections.md): What projections are and how they fit in CQRS.
    - [Projectors](../concepts/building-blocks/projectors.md): How projectors maintain projections.

    **Guides:**

    - [Projections](../guides/consume-state/projections.md): Defining and configuring projections.
    - [Projectors](../guides/consume-state/projectors.md): Defining projectors and handling events.
