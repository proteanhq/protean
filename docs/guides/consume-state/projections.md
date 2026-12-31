# Projections

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Why not just query the aggregate directly? You can, but aggregates are designed
for consistency, not for read performance. Loading a full aggregate graph just
to display a dashboard row is wasteful. Projections solve this by maintaining a
separate, flattened view that is shaped for the query, not for the write model.
They're the "read side" of CQRS.

Projections are populated in response to domain events by
[projectors](./projectors.md).

## Defining a Projection

A projection is a class that subclasses `Projection`.

```python hl_lines="9"
--8<-- "guides/consume-state/projections/001/domain.py:projection"
```

### Configuration Options

The [`Projection`](../../reference/domain-elements/element-bases.md#projection)
reference lists each class keyword it accepts.
[Storage Options](#storage-options) covers `database` and `cache`.
[Indexes on projections](../domain-definition/indexes.md#indexes-on-projections)
covers `indexes`.

!!! warning "Default `limit=100` caps query results"
    All projection queries are capped at `limit` results by default. If your
    projection has more than 100 records and you query without an explicit
    `.limit()`, only the first 100 are returned. Override this with the
    `limit` class keyword or use `.limit(n)` in queries:

    ```python
    --8<-- "guides/consume-state/projections/001/domain.py:limit"
    ```

### Storage Options

Projections can be stored in either a database or a cache, but not both
simultaneously:

```python
# fragment
# Database storage (default)
class ProductInventory(Projection, database="postgres"):
    ...

# Cache storage
class ProductInventory(Projection, cache="redis"):
    ...
```

When both `cache` and `database` are specified, the `cache` parameter takes
precedence.

A cache stores each projection under its identifier. `Cache.add()` and
`Cache.remove()` raise `IncorrectUsageError` for a projection whose identifier
is `None`.

### Supported Field Types

Projections support basic field types (`str`, `int`, `float`,
`datetime.datetime`, `bool`, etc.) and value objects.
A field whose type names an entity or an aggregate raises
`IncorrectUsageError`. A quoted name raises once it resolves, when the class statement runs
or at `domain.init()`. Declare a value object with the
fields the projection needs, and use it as the type.

The database stores a value object field as one column per inner field:

```python
--8<-- "guides/consume-state/projections/001/domain.py:value-object-field"
```

A query names an inner field by its path, `<field>__<inner field>`:

```python
--8<-- "guides/consume-state/projections/001/domain.py:shadow-field-query"
```

The constructor takes the value object, and `from_dict` takes a dict of its
fields. A keyword with a column name, such as `shipping_address_city="Pune"`, raises a `ValidationError`
that says to pass `shipping_address=Address(...)` instead. An annotated
value object field with no default must be given when the projection is built.
Leaving it out raises `ValidationError` with `{'<field>': ['is required']}`.

## Querying Projections

Use `domain.view_for()` to get a read-only interface for any projection:

```python
--8<-- "guides/consume-state/projections/001/domain.py:query"
```

### ReadView API

The `ReadView` returned by `domain.view_for()` exposes these methods:

| Method | Signature | Returns | Description |
|--------|-----------|---------|-------------|
| `get` | `get(identifier)` | Projection instance | Look up a single record by its identifier. Raises `ObjectNotFoundError` if not found. |
| `find_by` | `find_by(**kwargs)` | Projection instance | Look up a single record matching the given field criteria. |
| `count` | `count()` | `int` | Return the total number of projection records. Accepts no arguments. |
| `exists` | `exists(identifier)` | `bool` | Check whether a record with the given identifier exists. |
| `query` | *(property)* | `ReadOnlyQuerySet` | Fluent query builder, supports `filter()`, `exclude()`, `order_by()`, `limit()`, `offset()`, and `all()`. |

!!! note "`count()` accepts no arguments"
    `view.count()` returns the total count of all records. To count records
    matching specific criteria, use the query builder:
    `view.query.filter(status="active").all().total`.

The `query` property returns a `ReadOnlyQuerySet`. The `ReadOnlyQuerySet`
supports all read operations: `filter()`, `exclude()`, `order_by()`, `limit()`,
`offset()`, and `all()`. It blocks mutations (`update`, `delete`) to enforce
CQRS read/write separation.

### Pagination

The `ResultSet` returned by `.all()` includes pagination properties:

```python
--8<-- "guides/consume-state/projections/001/domain.py:pagination"
```

`ReadView` does not expose `add()`, `_dao`, or any mutation methods. It is safe
to pass to API endpoints and query handlers without risking accidental writes.

For write operations (used inside projectors), continue using
`domain.repository_for()`:

```python
--8<-- "guides/consume-state/projections/001/domain.py:write"
```

!!! note
    `domain.view_for()` is specifically for projections. To query aggregates,
    use [repositories](../change-state/retrieve-aggregates.md) with custom
    query methods.

### Cache-backed projections

When a projection is stored in a cache (Redis, in-memory), `view.get()` and
`view.exists()` work as expected. `view.count()` works when the cache
declares the `CacheCapabilities.PATTERN_MATCH`
[capability](../../reference/adapters/cache/index.md#methods-that-need-a-capability), and
raises `NotSupportedError` otherwise. `view.query` and `view.find_by()` raise
`NotSupportedError` because cache backends are key-value stores and do not
support field-based filtering.

### Three levels of read access

Protean provides three levels of read access to projections:

| Level | Entry point | When to use |
|-------|-------------|-------------|
| **Pipeline** | `domain.dispatch(query)` | Named queries with validation and structured read logic |
| **Facade** | `domain.view_for(Projection)` | Read-only projection access without handler ceremony |
| **Raw** | `domain.connection_for(Projection)` | Technology-specific queries (SQL, Elasticsearch DSL, Redis) |

`domain.view_for(Projection)` returns a `ReadView`, the default and read-only
by design. `domain.connection_for(Projection)` returns the raw DB or cache
connection, for queries the `ReadView` cannot run.

To *write* to a projection (inside a projector), use
`domain.repository_for(Projection)`. That is the write path, not a read level.

### Raw connection access

To run technology-specific queries that `QuerySet` cannot express, such as SQL
aggregations, Elasticsearch DSL, or Redis `SCAN` commands, use
`domain.connection_for()`:

```python
--8<-- "guides/consume-state/projections/001/domain.py:connection"
```

The method automatically routes to the correct provider or cache based on
the projection's configuration. For database-backed projections it returns
the database provider's connection; for cache-backed projections it returns
the cache client.

---

!!! seealso "See also"
    **Concept overview:** [Projections](../../concepts/building-blocks/projections.md): Read-optimized views in CQRS.

    **Related guides:**

    - [Projectors](./projectors.md): How to define and configure projectors that maintain projections.
    - [Rebuild a Projection](./rebuild-projections.md): How to rebuild a projection in place or without downtime.
    - [Query Handlers](./query-handlers.md): How to dispatch structured read intents via `domain.dispatch()`.
    - [Monitor the System](../../guides/server/monitoring.md#monitoring-projection-staleness): Check projection staleness, lag, and row counts.

    **Patterns:**

    - [Projection Granularity](../../patterns/projection-granularity.md): How many projections to create and what each should contain.
    - [Projection Rebuilds as Deployment](../../patterns/projection-rebuilds-as-deployment.md): Treating projection rebuilds as standard deployment operations.
