---
section: true
order: 250
checklist: migrate-data
---
## `exact` and `in` on a list or set field compare the whole collection

On a list or set field, such as `tags: list[str]`, `exact` and `in` now compare
the whole collection. `exact` takes one collection, and `in` takes a list of
collections. A list compares the order of its items and
repeated items. A set compares neither. An empty collection matches an empty
one, and never matches `None`.

SQLite, MariaDB and SQL Server compare the stored JSON text. On these
databases, a list of dicts does not match when the keys of a dict are in
another order, and `[1, 2]` does not match a stored `[1.0, 2.0]`. On these
databases and on MySQL, `Decimal("10.5")` does not match a stored
`Decimal("10.50")`. The reference gives
[more examples](../../reference/api/queryset.md#values-that-a-json-comparison-misses).

The adapters used to read these filters in different ways:

- MySQL found no row for `tags=["a", "b"]`, and none for a filter by a whole
  `dict` value.
- Elasticsearch matched one item, so `tags="a"` matched `["a", "b"]`.
- Each other adapter found no row for `tags="a"`, or raised a database error.
- On some adapters, a list field filtered by an equal tuple found no row. A set
  field filtered by the same items in another order found no row either.
- SQL Server ignored case for `in` on a list, set or `dict` field. It now
  compares case.
- On SQLite, MySQL and MariaDB, a negated `exact` or `in`, such as
  `exclude(settings={"k": 1})`, returned the rows that hold `None` in a `dict`
  field or a required optional list field. It now leaves them out, as the memory
  adapter does.

On every adapter, `exact` and `in` on a list or set field now raise
`IncorrectUsageError` for a single item, such as `tags="a"` or
`tags__in=["a", "b"]`.

Two databases cannot compare every collection, and now raise
`NotImplementedError`:

- Elasticsearch raises for `exact` and `in` on every list or set field, for any
  value except a single item.
- PostgreSQL raises for `in`, and for `exact` with any value except `None`, on a
  field it stores as `JSON`. Examples are a `dict`, a list of dicts, a list of
  value objects, and a list with no item type. A filter by a collection or a
  dict raised a database error before. A single item on a list field raises
  `IncorrectUsageError`, as on every adapter.

### Who is affected

- **A filter that passes one item to `exact` or `in` on a list or set field**:
  The filter raises `IncorrectUsageError`.
- **A filter by a whole collection or `None` with `exact` or `in` on a list or
  set field on Elasticsearch**: The filter raises `NotImplementedError`.
- **An aggregate on Elasticsearch with a `unique=True` list or set field**:
  Creating the aggregate raises `NotImplementedError` when the list holds items,
  or when the set field holds any set, an empty one included. Updating such an
  aggregate with the `update` method of a query or a DAO raises the same error.
  The uniqueness check filters by the whole value.
- **A filter with `in` on a list, set or `dict` field on SQL Server**: The
  filter no longer matches text that differs only in case.
- **Code that catches a database error from `exact` or `in` on a `JSON` column
  on PostgreSQL**: The filter raises `NotImplementedError`.

### How to migrate

On the memory, PostgreSQL and Elasticsearch adapters, pass a one-item list to
`contains` to match one item. Use `overlap` to match at least one of several
items. Both lookups need a field whose items are single values of a declared
type, such as `list[str]`:

```python
# fragment
# Before
repository.query.filter(tags="urgent")
repository.query.filter(tags__in=["urgent", "overdue"])

# After
repository.query.filter(tags__contains=["urgent"])
repository.query.filter(tags__overlap=["urgent", "overdue"])
```

On Elasticsearch, `overlap` can miss a text item, such as `"Urgent"` or
`"in-progress"`. To match such items, combine one `contains` filter per item
with `Q` and `|`. See
[Field Mapping](../../reference/adapters/database/elasticsearch.md#field-mapping).

SQLite, MySQL, MariaDB and SQL Server raise `NotImplementedError` for `contains`
and `overlap` on a list or set field. On these databases, load the aggregates and
compare the items in Python.

On Elasticsearch, use `isnull` to match a missing value. To compare the whole
collection, load the matching aggregates and compare the field in Python.
