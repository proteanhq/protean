# Projections

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define a view of your data that is shaped for reading, and how to query
it. [Projectors](./projectors.md) fill the view from events. To learn what a projection is
for, see [Projections](../../concepts/building-blocks/projections.md).

## Define a projection {#defining-a-projection}

Subclass `Projection`, and add a field for each value that the reader needs:

```python hl_lines="9"
--8<-- "guides/consume-state/projections/001/domain.py:projection"
```

The [`Projection` reference][protean.Projection] lists every class keyword. To add an
index, see [Indexes on projections](../domain-definition/indexes.md#indexes-on-projections).

### Group fields in a value object

Define a value object with the fields that belong together, and use it as the type:

```python
--8<-- "guides/consume-state/projections/001/domain.py:value-object-field"
```

The database stores each field of the value object in its own column. To filter on one of
them, join the two field names with two underscores:

```python
--8<-- "guides/consume-state/projections/001/domain.py:shadow-field-query"
```

To build the projection, pass the value object, as in
`shipping_address=Address(city="Pune")`. The
[`Projection` rules](../../reference/domain-elements/element-bases.md#projection) state
which field types a projection accepts.

### Raise the query limit

A query returns at most `limit` records, 100 by default. Set the `limit` class keyword to
change the number for every query, or call `.limit()` on one query:

```python
--8<-- "guides/consume-state/projections/001/domain.py:limit"
```

## Choose where to store the projection

Name a database in `database`, or a cache in `cache`:

```python
# fragment
# Database storage (default)
class ProductInventory(Projection, database="postgres"):
    ...

# Cache storage
class ProductInventory(Projection, cache="redis"):
    ...
```

Choose a database when you filter or sort the records. A cache finds a record by its
identifier only.

## Query a projection {#querying-projections}

Pass the projection to `domain.view_for()`, and read through the view it returns:

```python
--8<-- "guides/consume-state/projections/001/domain.py:query"
```

!!! warning "A query returns 100 records by default"
    When the projection holds more records, the query leaves out the rest and raises no
    error. [Raise the query limit](#raise-the-query-limit) to read more.

### Choose a method of the view {#readview-api}

- **One record by its identifier**: Call `view.get()`. It raises `ObjectNotFoundError`
  when no record has the identifier.
- **One record by other fields**: Call `view.find_by()`.
- **Several records**: Chain `filter()`, `exclude()` and `order_by()` on `view.query`, and
  end with `all()`.
- **The number of all records**: Call `view.count()`.
- **The number of matching records**: Call `count()` on the query, as in
  `view.query.filter(stock_quantity=0).count()`.
- **Whether a record exists**: Call `view.exists()` with the identifier.

On a projection in a cache, use `get()` and `exists()`. `view.query` and `find_by()` raise
`NotSupportedError` there. The [`ReadView` reference][protean.core.view.ReadView] states
when `count()` works on a cache.

To query an aggregate, [use its repository](../change-state/retrieve-aggregates.md).

### Show one page of results {#pagination}

Call `limit()` and `offset()`, and read the page details from the result:

```python
--8<-- "guides/consume-state/projections/001/domain.py:pagination"
```

### Choose an entry point for the read {#three-levels-of-read-access}

- **Most reads**: Use `domain.view_for()`.
- **A read that several callers share**: Define a query, and send it with
  `domain.dispatch()`. [Query Handlers](./query-handlers.md) shows how.
- **A read that the view cannot run**: Use `domain.connection_for()`.

### Run a query in the language of the database {#raw-connection-access}

Call `domain.connection_for()` to get the client of the database or cache that stores the
projection. Use it for a SQL aggregation, an Elasticsearch query or a Redis `SCAN`:

```python
--8<-- "guides/consume-state/projections/001/domain.py:connection"
```

## Write a record

In a projector, save a record in a database through the repository of the projection:

```python
--8<-- "guides/consume-state/projections/001/domain.py:write"
```

A projection in a cache has no repository, and `repository_for()` raises
`IncorrectUsageError` for it. Call `domain.cache_for(ProductInventory).add(inventory_record)`
instead.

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
