# Projections

CQRS ES

Here is how to define a view of your data that is shaped for reading, and how to query it. [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md) fill the view from events. To learn what a projection is for, see [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md).

## Define a projection

Subclass `Projection`, and add a field for each value that the reader needs:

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

The Projection reference lists every class keyword. To add an index, see [Indexes on projections](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/#indexes-on-projections).

### Group fields in a value object

Define a value object with the fields that belong together, and use it as the type:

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

The database stores each field of the value object in its own column. To filter on one of them, join the two field names with two underscores:

```
springfield_orders = (
    domain.view_for(OrderSummary)
    .query.filter(shipping_address__city="Springfield")
    .all()
)
```

To build the projection, pass the value object, as in `shipping_address=Address(city="Pune")`. The [`Projection` rules](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#projection) state which field types a projection accepts.

### Raise the query limit

A query returns at most `limit` records, 100 by default. Set the `limit` class keyword to change the number for every query, or call `.limit()` on one query:

```
# Override the default limit on the projection
class LargeReport(Projection, limit=500):
    report_id: str = auto(identifier=True)
    title: str | None = field(max_length=200, default=None)


# Or override per-query
view = domain.view_for(LargeReport)
reports = view.query.limit(1000).all()
```

## Choose where to store the projection

Name a database in `database`, or a cache in `cache`:

```
# fragment
# Database storage (default)
class ProductInventory(Projection, database="postgres"):
    ...

# Cache storage
class ProductInventory(Projection, cache="redis"):
    ...
```

Choose a database when you filter or sort the records. A cache finds a record by its identifier only.

## Query a projection

Pass the projection to `domain.view_for()`, and read through the view it returns:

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

A query returns 100 records by default

When the projection holds more records, the query leaves out the rest and raises no error. [Raise the query limit](#raise-the-query-limit) to read more.

### Choose a method of the view

- **One record by its identifier**: Call `view.get()`. It raises `ObjectNotFoundError` when no record has the identifier.
- **One record by other fields**: Call `view.find_by()`.
- **Several records**: Chain `filter()`, `exclude()` and `order_by()` on `view.query`, and end with `all()`.
- **The number of all records**: Call `view.count()`.
- **The number of matching records**: Call `count()` on the query, as in `view.query.filter(stock_quantity=0).count()`.
- **Whether a record exists**: Call `view.exists()` with the identifier.

On a projection in a cache, use `get()` and `exists()`. `view.query` and `find_by()` raise `NotSupportedError` there. The ReadView reference states when `count()` works on a cache.

To query an aggregate, [use its repository](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md).

### Show one page of results

Call `limit()` and `offset()`, and read the page details from the result:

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

### Choose an entry point for the read

- **Most reads**: Use `domain.view_for()`.
- **A read that several callers share**: Define a query, and send it with `domain.dispatch()`. [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md) shows how.
- **A read that the view cannot run**: Use `domain.connection_for()`.

### Run a query in the language of the database

Call `domain.connection_for()` to get the client of the database or cache that stores the projection. Use it for a SQL aggregation, an Elasticsearch query or a Redis `SCAN`:

```
conn = domain.connection_for(OrderSummary)
# conn is the raw SQLAlchemy session, Elasticsearch client,
# Redis client, etc., depending on the projection's backing store
```

## Write a record

In a projector, save a record in a database through the repository of the projection:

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

A projection in a cache has no repository, and `repository_for()` raises `IncorrectUsageError` for it. Call `domain.cache_for(ProductInventory).add(inventory_record)` instead.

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
