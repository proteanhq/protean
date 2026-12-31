# Projections

CQRS ES

Why not just query the aggregate directly? You can, but aggregates are designed for consistency, not for read performance. Loading a full aggregate graph just to display a dashboard row is wasteful. Projections solve this by maintaining a separate, flattened view that is shaped for the query, not for the write model. They're the "read side" of CQRS.

Projections are populated in response to domain events by [projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md).

## Defining a Projection

A projection is a class that subclasses `Projection`.

```
import datetime

from protean import Domain, Projection, ValueObject
from protean.fields import auto, field

domain = Domain(name="Inventory")


class ProductInventory(Projection):
    """Projection for product inventory data optimized for querying."""

    product_id: str = auto(identifier=True)
    name: str = field(max_length=100)
    description: str
    price: float
    stock_quantity: int = 0
    last_updated: datetime.datetime | None = None
```

### Configuration Options

The [`Projection`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection) reference lists each class keyword it accepts. [Storage Options](#storage-options) covers `database` and `cache`. [Indexes on projections](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/#indexes-on-projections) covers `indexes`.

Default `limit=100` caps query results

All projection queries are capped at `limit` results by default. If your projection has more than 100 records and you query without an explicit `.limit()`, only the first 100 are returned. Override this with the `limit` class keyword or use `.limit(n)` in queries:

```
# Override the default limit on the projection
class LargeReport(Projection, limit=500):
    report_id: str = auto(identifier=True)
    title: str | None = field(max_length=200, default=None)


# Or override per-query
view = domain.view_for(LargeReport)
reports = view.query.limit(1000).all()
```

### Storage Options

Projections can be stored in either a database or a cache, but not both simultaneously:

```
# fragment
# Database storage (default)
class ProductInventory(Projection, database="postgres"):
    ...

# Cache storage
class ProductInventory(Projection, cache="redis"):
    ...
```

When both `cache` and `database` are specified, the `cache` parameter takes precedence.

A cache stores each projection under its identifier. `Cache.add()` and `Cache.remove()` raise `IncorrectUsageError` for a projection whose identifier is `None`.

### Supported Field Types

Projections support basic field types (`str`, `int`, `float`, `datetime.datetime`, `bool`, etc.) and value objects. A field whose type names an entity or an aggregate raises `IncorrectUsageError`. A quoted name raises once it resolves, when the class statement runs or at `domain.init()`. Declare a value object with the fields the projection needs, and use it as the type.

The database stores a value object field as one column per inner field:

```
class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total_amount: float | None = None
    shipping_address: Address | None = None  # Stored as shipping_address_street, etc.
```

A query names an inner field by its path, `<field>__<inner field>`:

```
springfield_orders = (
    domain.view_for(OrderSummary)
    .query.filter(shipping_address__city="Springfield")
    .all()
)
```

The constructor takes the value object, and `from_dict` takes a dict of its fields. A keyword with a column name, such as `shipping_address_city="Pune"`, raises a `ValidationError` that says to pass `shipping_address=Address(...)` instead. An annotated value object field with no default must be given when the projection is built. Leaving it out raises `ValidationError` with `{'<field>': ['is required']}`.

## Querying Projections

Use `domain.view_for()` to get a read-only interface for any projection:

```
domain.init()

# A record that a projector has already written
with domain.domain_context():
    domain.repository_for(ProductInventory).add(
        ProductInventory(
            product_id="abc-123",
            name="Keyboard",
            description="Mechanical keyboard",
            price=89.0,
            stock_quantity=4,
        )
    )

view = domain.view_for(ProductInventory)

# Single lookup by identifier
item = view.get("abc-123")

# Fluent filtering via ReadOnlyQuerySet
results = view.query.filter(stock_quantity__lt=10).order_by("name").all()

for item in results:
    print(f"{item.name}: {item.stock_quantity} remaining")

# Convenience single-item lookup by criteria
item = view.find_by(product_id="abc-123")

# Total count and existence checks
total = view.count()
found = view.exists("abc-123")
```

### ReadView API

The `ReadView` returned by `domain.view_for()` exposes these methods:

| Method    | Signature            | Returns             | Description                                                                                               |
| --------- | -------------------- | ------------------- | --------------------------------------------------------------------------------------------------------- |
| `get`     | `get(identifier)`    | Projection instance | Look up a single record by its identifier. Raises `ObjectNotFoundError` if not found.                     |
| `find_by` | `find_by(**kwargs)`  | Projection instance | Look up a single record matching the given field criteria.                                                |
| `count`   | `count()`            | `int`               | Return the total number of projection records. Accepts no arguments.                                      |
| `exists`  | `exists(identifier)` | `bool`              | Check whether a record with the given identifier exists.                                                  |
| `query`   | *(property)*         | `ReadOnlyQuerySet`  | Fluent query builder, supports `filter()`, `exclude()`, `order_by()`, `limit()`, `offset()`, and `all()`. |

`count()` accepts no arguments

`view.count()` returns the total count of all records. To count records matching specific criteria, use the query builder: `view.query.filter(status="active").all().total`.

The `query` property returns a `ReadOnlyQuerySet`. The `ReadOnlyQuerySet` supports all read operations: `filter()`, `exclude()`, `order_by()`, `limit()`, `offset()`, and `all()`. It blocks mutations (`update`, `delete`) to enforce CQRS read/write separation.

### Pagination

The `ResultSet` returned by `.all()` includes pagination properties:

```
page = view.query.order_by("name").limit(20).offset(40).all()

items = page.items  # The actual result items
total = page.total  # Total matching records across all pages
has_next = page.has_next  # True if more pages exist
has_prev = page.has_prev  # True if previous pages exist
number = page.page  # Current page number
page_size = page.page_size  # Items per page
total_pages = page.total_pages  # Total number of pages
```

`ReadView` does not expose `add()`, `_dao`, or any mutation methods. It is safe to pass to API endpoints and query handlers without risking accidental writes.

For write operations (used inside projectors), continue using `domain.repository_for()`:

```
with domain.domain_context():
    repo = domain.repository_for(ProductInventory)
    inventory_record = ProductInventory(
        product_id="def-456",
        name="Mouse",
        description="Wireless mouse",
        price=25.0,
        stock_quantity=12,
    )
    repo.add(inventory_record)
```

Note

`domain.view_for()` is specifically for projections. To query aggregates, use [repositories](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md) with custom query methods.

### Cache-backed projections

When a projection is stored in a cache (Redis, in-memory), `view.get()` and `view.exists()` work as expected. `view.count()` works when the cache declares the `CacheCapabilities.PATTERN_MATCH` [capability](https://docs.proteanhq.com/dev/reference/adapters/cache/#methods-that-need-a-capability), and raises `NotSupportedError` otherwise. `view.query` and `view.find_by()` raise `NotSupportedError` because cache backends are key-value stores and do not support field-based filtering.

### Three levels of read access

Protean provides three levels of read access to projections:

| Level        | Entry point                         | When to use                                                 |
| ------------ | ----------------------------------- | ----------------------------------------------------------- |
| **Pipeline** | `domain.dispatch(query)`            | Named queries with validation and structured read logic     |
| **Facade**   | `domain.view_for(Projection)`       | Read-only projection access without handler ceremony        |
| **Raw**      | `domain.connection_for(Projection)` | Technology-specific queries (SQL, Elasticsearch DSL, Redis) |

`domain.view_for(Projection)` returns a `ReadView`, the default and read-only by design. `domain.connection_for(Projection)` returns the raw DB or cache connection, for queries the `ReadView` cannot run.

To *write* to a projection (inside a projector), use `domain.repository_for(Projection)`. That is the write path, not a read level.

### Raw connection access

To run technology-specific queries that `QuerySet` cannot express, such as SQL aggregations, Elasticsearch DSL, or Redis `SCAN` commands, use `domain.connection_for()`:

```
conn = domain.connection_for(OrderSummary)
# conn is the raw SQLAlchemy session, Elasticsearch client,
# Redis client, etc., depending on the projection's backing store
```

The method automatically routes to the correct provider or cache based on the projection's configuration. For database-backed projections it returns the database provider's connection; for cache-backed projections it returns the cache client.

______________________________________________________________________

See also

**Concept overview:** [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): Read-optimized views in CQRS.

**Related guides:**

- [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md): How to define and configure projectors that maintain projections.
- [Rebuild a Projection](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md): How to rebuild a projection in place or without downtime.
- [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md): How to dispatch structured read intents via `domain.dispatch()`.
- [Monitor the System](https://docs.proteanhq.com/dev/guides/server/monitoring/#monitoring-projection-staleness): Check projection staleness, lag, and row counts.

**Patterns:**

- [Projection Granularity](https://docs.proteanhq.com/dev/patterns/projection-granularity/index.md): How many projections to create and what each should contain.
- [Projection Rebuilds as Deployment](https://docs.proteanhq.com/dev/patterns/projection-rebuilds-as-deployment/index.md): Treating projection rebuilds as standard deployment operations.
