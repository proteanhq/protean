# Declaring Indexes

Applies to: DDD · CQRS · Event Sourcing

When an aggregate or entity is queried by anything other than its identifier, the persistence layer needs an index to keep that query fast. Protean lets you declare those indexes in the domain layer, next to the aggregate, with the `indexes=` option. The framework creates them on every database adapter that can support them.

Here is how to declare indexes. For the full `Index` option reference see [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md); for guidance on *which* indexes to add, see [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md).

______________________________________________________________________

## Declare an index on an aggregate

Pass a list of `Index` objects as the `indexes=` class keyword. Each `Index` names the fields it covers:

```
from protean import Index


class Customer(
    Aggregate,
    indexes=[
        Index("email", unique=True),
        Index("status"),
    ],
):
    email: str = field(max_length=255)
    status: str = field(max_length=32, default="active")
```

`Index("email", unique=True)` enforces uniqueness; `Index("status")` is a plain lookup index. That is the whole surface for the common case.

______________________________________________________________________

## Composite and descending indexes

List several fields to build a composite index. The order matters. It should match how you filter and sort. Use `desc=` for the fields that are read in descending order:

```
class Job(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
    ],
):
    status: str | None = field(max_length=32, default=None)
    priority: int = 0
```

This index supports a query that filters on `status` and returns the highest `priority` first. The database uses the one index for both the filter and the sort.

______________________________________________________________________

## Partial indexes

A partial index covers only the rows matching a predicate. When the rows you query are a small slice of the table, this keeps the index tiny. Pass a [`Q`](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md) predicate as `where=`:

```
from protean import Index, Q


class Task(
    Aggregate,
    indexes=[
        Index("status", where=Q(status__in=["pending", "failed"]), name="ix_active"),
    ],
):
    status: str | None = field(max_length=32, default=None)
```

Only `pending` and `failed` rows are indexed, not the (usually far larger) completed archive. Partial indexes are honored on PostgreSQL and SQLite. On other backends, Protean drops the predicate with a warning and creates a full index instead, so your declaration stays portable.

______________________________________________________________________

## Covering indexes

`include=` adds non-key columns to the index so a query can be answered from the index alone, without reading the row:

```
class Job(
    Aggregate,
    indexes=[
        Index("status", include=("priority",), name="ix_status_cover"),
    ],
):
    status: str | None = field(max_length=32, default=None)
    priority: int | None = None
```

Covering columns are honored on PostgreSQL and SQL Server; elsewhere they are dropped (with a warning).

______________________________________________________________________

## Indexes on entities

Entities accept the same `indexes=` option as aggregates:

```
class Order(Aggregate):
    customer_id: str | None = field(max_length=64, default=None)
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of=Order, indexes=[Index("sku", unique=True)]):
    sku: str | None = field(max_length=64, default=None)
    quantity: int | None = None
```

______________________________________________________________________

## Indexes on event-sourced aggregates

Protean raises `IncorrectUsageError` for `Index(..., unique=True)` on an event-sourced aggregate or on any entity in its cluster. The event store keeps one stream per aggregate, and it cannot check a value across aggregates. `domain.init()` raises the error, and `protean check` reports it. A non-unique `Index` passes. The same rule covers [`unique=True` on a field](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#enforcing-uniqueness).

______________________________________________________________________

## Indexes on projections

Projections are read-optimized query models, so they are often the most important place to declare indexes. They accept the same `indexes=` option:

```
class OrderSummary(Projection, indexes=[Index("status"), Index("customer_id")]):
    id: str = auto(identifier=True)
    status: str | None = field(max_length=32, default=None)
    customer_id: str | None = field(max_length=64, default=None)
```

Database-backed projections get the indexes at table creation. Cache-backed projections (for example a Redis-backed projection) silently ignore them.

## Reuse index declarations

`Index` is a plain object, so you can define indexes once and reference them, handy for a shared convention or to keep a long class statement readable:

```
ACTIVE_TASKS = Index(
    "status",
    "priority",
    desc=("priority",),
    where=Q(status__in=["pending", "failed"]),
    name="ix_active",
)


class Task(Aggregate, indexes=[ACTIVE_TASKS, Index("correlation_id")]):
    status: str | None = field(max_length=32, default=None)
    priority: int = 0
    correlation_id: str | None = field(max_length=64, default=None)
```

______________________________________________________________________

## Dialect-specific indexes

For an index the portable API cannot express (a GIN index on a JSON column, an expression index, a dialect-only option), drop down to raw DDL with `Index.from_sql`. A raw index belongs to the storage, so you declare it on the aggregate's [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md). Protean emits it only when the configured dialect matches:

```
class Document(Aggregate):
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


class DocumentModel(
    DatabaseModel,
    part_of=Document,
    indexes=(
        Index.from_sql(
            "postgresql",
            "CREATE INDEX ix_doc_data_gin ON document USING gin (data jsonb_path_ops)",
        ),
    ),
):
    pass
```

Keep portable indexes (uniqueness, composite ordering) as `Index(...)` on the aggregate. Use `Index.from_sql` on the database model only for storage-specific tuning. An `Index.from_sql` entry on the aggregate raises `IncorrectUsageError`.

______________________________________________________________________

## Create the indexes

On SQLAlchemy providers, declared indexes are created together with the table:

```
protean db setup
```

`protean db setup` never changes a table that exists, so it does not add a new index to a live table. On a database that holds data, write a migration for the index instead; see [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md).

To review the DDL first, or to apply it through your own migration tooling, render per-dialect `.sql` files instead of executing anything:

```
protean schema render --indexes --domain=my_app.domain
```

This writes `<table_name>.indexes.<dialect>.sql` files under `.protean/schemas/`. See [`protean schema render`](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-render).

The memory provider does not render DDL, but it does enforce declared unique indexes (`Index(..., unique=True)`). On the memory provider, a duplicate insert or update against a single-column or composite unique index raises `ValidationError`, the same error Protean raises for a field-level `unique=True`. (A SQL backend rejects the same duplicate at the database instead.) NULLs are treated as distinct, following PostgreSQL/SQLite semantics. Non-unique indexes remain inert on the memory provider, so you can develop against it and move to a SQL backend without changing the domain.

Validation

Index declarations are checked when the domain initializes. `Domain.init()` raises `IncorrectUsageError` when a name in `fields`, `include` or `where` is not one a query can use, and when a `desc` entry is not in `fields`. An index names a value object's attribute by its path, such as `address__city`, and the link to a parent by its name, such as `order_id`. The [Indexes reference](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#validation) lists every check.

______________________________________________________________________

## See also

- [Indexes reference](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md): Every `Index` option.
- [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md): Choosing what to index.
- [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): The queries indexes accelerate.
