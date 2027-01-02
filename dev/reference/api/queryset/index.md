# QuerySet

Chainable query builder for repository data access. QuerySets support filtering, excluding, ordering, pagination, and lookup operations.

See [Retrieve Aggregates guide](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md) for practical usage.

Each call to `QuerySet.update()` or `DAO.update()` emits a `RemovedInProtean020Warning`. Protean 0.20.0 removes both methods.

A chainable, lazy query over one aggregate's or entity's data store.

A filter, sort, limit, offset or field-selection method returns a new QuerySet and runs no query. The query runs when you call `all()`, which returns a `ResultSet`. It also runs when you call `len()`, `bool()` or `list()` on the QuerySet, iterate over it, slice it, test it with `in`, or read a property such as `total` or `first`. A test with `in` needs an identifier named `id`.

The QuerySet keeps a non-empty result of its last run, and iterating or slicing again reuses it. An empty result is not kept, so the query runs again. When the Unit of Work transaction has changed since that run, the query runs again. `all()` always runs the query again, so call it to see changes made since the last run.

| PARAMETER     | DESCRIPTION                                                                                                                                                                |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `owner_dao`   | The DAO that runs the query. **TYPE:** `DAO`                                                                                                                               |
| `domain`      | The domain that registers entity_cls. **TYPE:** `Domain`                                                                                                                   |
| `entity_cls`  | The aggregate or entity class to query. **TYPE:** \`type\[Entity                                                                                                           |
| `criteria`    | The filter conditions. Defaults to no condition. **TYPE:** \`Q                                                                                                             |
| `offset`      | The number of records to skip. **TYPE:** `int` **DEFAULT:** `0`                                                                                                            |
| `limit`       | The most records to fetch. Defaults to the limit option of entity_cls. **TYPE:** \`int                                                                                     |
| `order_by`    | The domain names to sort by. A leading - sorts in descending order. When empty, a projection's query sorts by the order_by option of the projection. **TYPE:** \`list[str] |
| `only_fields` | The domain names to fetch. None fetches full entities. **TYPE:** \`list[str]                                                                                               |

Source code in `src/protean/core/queryset.py`

```
def __init__(
    self,
    owner_dao: "DAO",
    domain: "Domain",
    entity_cls: type["Entity | Projection"],
    criteria: Q | None = None,
    offset: int = 0,
    limit: int | None = None,
    order_by: list[str] | str | None = None,
    only_fields: list[str] | None = None,
) -> None:
    self._owner_dao = owner_dao
    self._domain = domain
    self._entity_cls = entity_cls
    self._criteria = criteria or Q()
    self._result_cache: ResultSet | None = None
    # The transaction the cache was filled in, and how to fill it again.
    self._result_cache_transaction: object | None = None
    self._refill_cache: Callable[[], ResultSet] | None = None
    self._offset = offset or 0

    # ``only()`` sets the field selection. ``None`` fetches full rows and
    # builds entities. A list fetches only those attributes and returns
    # read-only ``Record`` objects.
    self._only_fields: list[str] | None = only_fields

    self._limit = limit or entity_cls.meta_.limit

    self._order_by: list[str]
    if order_by:
        # A copy, so a clone that extends its list leaves this one alone.
        self._order_by = [order_by] if isinstance(order_by, str) else list(order_by)
    else:
        self._order_by = []
```

## total

```
total: int
```

Return the number of records that match, before `offset` and `limit` apply.

## items

```
items: list[Any]
```

Return the fetched records.

## first

```
first: Any | None
```

Return the first fetched record, or `None` when there is none.

## last

```
last: Any | None
```

Return the last fetched record, or `None` when there is none.

## has_next

```
has_next: bool
```

Return True if more pages exist beyond the current one.

## has_prev

```
has_prev: bool
```

Return True if this page has items and starts after the first item (offset > 0).

## page

```
page: int
```

Return the current page number, counted from 1.

## page_size

```
page_size: int | None
```

Return the most records per page, or `None` when there is no limit.

## total_pages

```
total_pages: int
```

Return the number of pages: 0 when nothing matches, and 1 when there is no limit.

## filter

```
filter(*args: Any, **kwargs: Any) -> Self
```

Return a new QuerySet with the given conditions joined to the existing ones by AND.

A key names a field, a link such as `order_id`, or a value object's attribute by its path, such as `ship__city`. A lookup can follow it, as in `ship__city__contains`.

| RAISES     | DESCRIPTION                                                                                                  |
| ---------- | ------------------------------------------------------------------------------------------------------------ |
| `KeyError` | A key or an F target is no domain name of a stored attribute, such as a stored name or a whole value object. |

Source code in `src/protean/core/queryset.py`

```
def filter(self, *args: Any, **kwargs: Any) -> Self:
    """Return a new QuerySet with the given conditions joined to the existing ones by AND.

    A key names a field, a link such as ``order_id``, or a value object's
    attribute by its path, such as ``ship__city``. A lookup can follow it,
    as in ``ship__city__contains``.

    Raises:
        KeyError: A key or an ``F`` target is no domain name of a stored
            attribute, such as a stored name or a whole value object.
    """
    return self._filter_or_exclude(False, *args, **kwargs)
```

## exclude

```
exclude(*args: Any, **kwargs: Any) -> Self
```

Return a new QuerySet that drops every record matching any of the given conditions.

Each keyword and each positional `Q` is negated on its own. The negated conditions join the existing ones by AND. `exclude(a=1, b=2)` keeps `NOT a=1 AND NOT b=2`. A positional `Q` with several conditions is negated as a whole. `exclude(Q(a=1, b=2))` drops only the records that match both. An empty `Q` drops nothing. `exclude(a=1)` keeps a record whose `a` is unset. A key follows the rule of :meth:`filter`.

Source code in `src/protean/core/queryset.py`

```
def exclude(self, *args: Any, **kwargs: Any) -> Self:
    """Return a new QuerySet that drops every record matching any of the given conditions.

    Each keyword and each positional ``Q`` is negated on its own. The negated
    conditions join the existing ones by AND. ``exclude(a=1, b=2)`` keeps
    ``NOT a=1 AND NOT b=2``. A positional ``Q`` with several conditions is
    negated as a whole. ``exclude(Q(a=1, b=2))`` drops only the records that
    match both. An empty ``Q`` drops nothing. ``exclude(a=1)`` keeps a record
    whose ``a`` is unset. A key follows the rule of :meth:`filter`.
    """
    return self._filter_or_exclude(True, *args, **kwargs)
```

## limit

```
limit(limit: int | None) -> Self
```

Return a new QuerySet that fetches at most `limit` records, or all with `None`.

Source code in `src/protean/core/queryset.py`

```
def limit(self, limit: int | None) -> Self:
    """Return a new QuerySet that fetches at most ``limit`` records, or all with ``None``."""
    clone = self._clone()

    if isinstance(limit, int) or limit is None:
        clone._limit = limit

    return clone
```

## offset

```
offset(offset: int) -> Self
```

Return a new QuerySet that skips the first `offset` records.

Source code in `src/protean/core/queryset.py`

```
def offset(self, offset: int) -> Self:
    """Return a new QuerySet that skips the first ``offset`` records."""
    clone = self._clone()

    if isinstance(offset, int):
        clone._offset = offset

    return clone
```

## order_by

```
order_by(order_by: list[str] | str) -> Self
```

Return a new QuerySet sorted by the given fields after any existing sort fields.

A leading `-` sorts a field in descending order. A value object's attribute is named by its path, such as `-ship__city`. On a projection, the `order_by` option is not an existing sort field: a call with at least one field replaces the option, and a call with no fields keeps it.

| RAISES     | DESCRIPTION                                     |
| ---------- | ----------------------------------------------- |
| `KeyError` | A name is no domain name of a stored attribute. |

Source code in `src/protean/core/queryset.py`

```
def order_by(self, order_by: list[str] | str) -> Self:
    """Return a new QuerySet sorted by the given fields after any existing sort fields.

    A leading ``-`` sorts a field in descending order. A value object's
    attribute is named by its path, such as ``-ship__city``. On a
    projection, the ``order_by`` option is not an existing sort field: a
    call with at least one field replaces the option, and a call with no
    fields keeps it.

    Raises:
        KeyError: A name is no domain name of a stored attribute.
    """
    clone = self._clone()

    if isinstance(order_by, str):
        order_by = [order_by]

    for key in order_by:
        self._names.parse_sort_key(key)
        if key not in clone._order_by:
            clone._order_by.append(key)

    return clone
```

## only

```
only(*field_names: str) -> Self
```

Return a QuerySet that fetches only the named fields.

The new QuerySet fetches only these columns, plus the identifier, which is always included. It yields read-only Record objects instead of domain entities. A `Record` has no behavior, runs no invariants and cannot be persisted, so `update()` and `delete()` raise `NotSupportedError` on a QuerySet with a selection.

Calling `only()` again replaces the selection. Calling it with no arguments clears the selection and restores full entities.

| PARAMETER      | DESCRIPTION                                                                                                                                                                                   |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `*field_names` | Domain names of the stored attributes to fetch. A value object's attribute is named by its path, such as ship\_\_city, and record["ship\_\_city"] reads it. **TYPE:** `str` **DEFAULT:** `()` |

| RAISES     | DESCRIPTION                                                                                                    |
| ---------- | -------------------------------------------------------------------------------------------------------------- |
| `KeyError` | A name is no domain name of a stored attribute, such as a stored name, a whole value object or an association. |

Source code in `src/protean/core/queryset.py`

```
def only(self, *field_names: str) -> Self:
    """Return a QuerySet that fetches only the named fields.

    The new QuerySet fetches only these columns, plus the identifier, which
    is always included. It yields read-only
    [`Record`][protean.core.queryset.Record] objects instead of domain
    entities. A ``Record`` has no behavior, runs no invariants and cannot be
    persisted, so ``update()`` and ``delete()`` raise ``NotSupportedError``
    on a QuerySet with a selection.

    Calling ``only()`` again replaces the selection. Calling it with no
    arguments clears the selection and restores full entities.

    Args:
        *field_names: Domain names of the stored attributes to fetch. A
            value object's attribute is named by its path, such as
            ``ship__city``, and ``record["ship__city"]`` reads it.

    Raises:
        KeyError: A name is no domain name of a stored attribute, such as a
            stored name, a whole value object or an association.
    """
    clone = self._clone()

    if not field_names:
        clone._only_fields = None
        return clone

    selected: list[str] = []
    # The identifier is always included so every Record is addressable.
    id_field_obj = id_field(self._entity_cls)
    if id_field_obj is not None:
        # A registered identity field gets its ``field_name`` from
        # ``__set_name__``. Only an unbound field has ``None``.
        assert id_field_obj.field_name is not None
        selected.append(id_field_obj.field_name)

    for name in field_names:
        self._names.resolve(name)
        if name not in selected:
            selected.append(name)

    clone._only_fields = selected
    return clone
```

## all

```
all(with_total: bool = True) -> ResultSet
```

Run the query and return the matching records.

| PARAMETER    | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                       |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `with_total` | False lets the adapter skip the total count, such as the separate SQL COUNT query. When only ResultSet.items is needed, pass False. The memory and SQLAlchemy adapters then set ResultSet.total to the number of fetched items. Elasticsearch sets it to the number of matches, up to 10,000. count() gives the full number. **TYPE:** `bool` **DEFAULT:** `True` |

Source code in `src/protean/core/queryset.py`

```
def all(self, with_total: bool = True) -> "ResultSet":
    """Run the query and return the matching records.

    Args:
        with_total: ``False`` lets the adapter skip the total count, such as
            the separate SQL ``COUNT`` query. When only ``ResultSet.items``
            is needed, pass ``False``. The memory and SQLAlchemy adapters
            then set ``ResultSet.total`` to the number of fetched items.
            Elasticsearch sets it to the number of matches, up to 10,000.
            ``count()`` gives the full number.
    """
    logger.debug(f"Query `{self.__class__.__name__}` objects with filters {self}")

    self._result_cache = None

    results = self._owner_dao.fetch(
        self._criteria,
        offset=self._offset,
        limit=self._limit,
        order_by=self._sort_keys(),
        with_total=with_total,
        fields=self._only_fields,
    )
    self._cache(results, lambda: self.all(with_total=with_total))
    return results
```

## count

```
count() -> int
```

Return the number of records that match the criteria.

The adapter runs one `SELECT COUNT(*)` or its equivalent and builds no entities. `offset`, `limit`, `order_by` and an `only()` selection do not apply.

Source code in `src/protean/core/queryset.py`

```
def count(self) -> int:
    """Return the number of records that match the criteria.

    The adapter runs one ``SELECT COUNT(*)`` or its equivalent and builds no
    entities. ``offset``, ``limit``, ``order_by`` and an ``only()``
    selection do not apply.
    """
    return self._owner_dao.count(self._criteria)
```

## update

```
update(*data: Any, apply_hooks: bool = True, **kwargs: Any) -> int
```

Update the matching aggregates and return how many were updated.

It updates at most `limit` aggregates. Call `limit(None)` first to update every match, or up to 10,000 on Elasticsearch.

.. deprecated:: 0.18.0 The patch-and-persist path is deprecated and is removed in v0.20.0. Load the matched aggregates, invoke a behaviour method on each, and persist each one with `repository.add()` instead.

Applies the values to each matched aggregate through `DAO.update()`, which takes the same `*data`, `apply_hooks` and keyword arguments. Each aggregate is saved on its own, with its own version check. Outside a Unit of Work, an error on one aggregate, such as `ExpectedVersionError`, leaves the aggregates before it saved.

| RETURNS | DESCRIPTION                       |
| ------- | --------------------------------- |
| `int`   | The number of aggregates updated. |

| RAISES              | DESCRIPTION                           |
| ------------------- | ------------------------------------- |
| `NotSupportedError` | The QuerySet has an only() selection. |

Source code in `src/protean/core/queryset.py`

```
def update(self, *data: Any, apply_hooks: bool = True, **kwargs: Any) -> int:
    """Update the matching aggregates and return how many were updated.

    It updates at most ``limit`` aggregates. Call ``limit(None)`` first to
    update every match, or up to 10,000 on Elasticsearch.

    .. deprecated:: 0.18.0
        The patch-and-persist path is deprecated and is removed in v0.20.0.
        Load the matched aggregates, invoke a behaviour method on each, and
        persist each one with ``repository.add()`` instead.

    Applies the values to each matched aggregate through
    ``DAO.update()``, which takes the same ``*data``, ``apply_hooks``
    and keyword arguments. Each aggregate is saved on its own, with its own
    version check. Outside a Unit of Work, an error on one aggregate, such
    as ``ExpectedVersionError``, leaves the aggregates before it saved.

    Returns:
        The number of aggregates updated.

    Raises:
        NotSupportedError: The QuerySet has an ``only()`` selection.
    """
    self._reject_if_projected("update")

    # Warn once for the whole bulk call, then drive the silent internal path
    # (``_apply_update``) per row so a batch does not re-warn once per item.
    warn_from_registry("queryset_update", "QuerySet.update()")

    updated_item_count = 0

    items = self.all()

    for item in items:
        self._owner_dao._apply_update(
            item, *data, apply_hooks=apply_hooks, **kwargs
        )
        updated_item_count += 1

    return updated_item_count
```

## raw

```
raw(query: Any, data: Any = None) -> ResultSet
```

Run a raw query on the database and return the matching entities.

The query is SQL on the SQLAlchemy adapter, and a JSON string of filter keys and values on the memory adapter. Protean sends the query to the database without checking it. Any error from the adapter or the database is raised unchanged. The SQLAlchemy adapter binds `data` to the query's named placeholders, such as `:name`.

`order_by`, `offset`, `limit` and any `only()` selection do not apply. The result always holds full entities, never `Record` objects.

| RAISES                | DESCRIPTION                                                                                       |
| --------------------- | ------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | data is neither None nor a mapping.                                                               |
| `NotSupportedError`   | The provider does not support raw queries, or the adapter cannot bind data and data is not empty. |

Source code in `src/protean/core/queryset.py`

```
def raw(self, query: Any, data: Any = None) -> "ResultSet":
    """Run a raw query on the database and return the matching entities.

    The query is SQL on the SQLAlchemy adapter, and a JSON string of filter
    keys and values on the memory adapter. Protean sends the query to the
    database without checking it. Any error from the adapter or the
    database is raised unchanged. The SQLAlchemy adapter binds ``data`` to
    the query's named placeholders, such as ``:name``.

    ``order_by``, ``offset``, ``limit`` and any ``only()`` selection do not
    apply. The result always holds full entities, never ``Record``
    objects.

    Raises:
        IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
        NotSupportedError: The provider does not support raw queries, or
            the adapter cannot bind ``data`` and ``data`` is not empty.
    """
    logger.debug(
        f"Query `{self.__class__.__name__}` objects with raw query {query}"
    )

    # Copy ``data`` deeply so a re-run binds this call's values, even after
    # the caller changes its dict or a value in it in place.
    data_copy = _copy_bind_values(data) if isinstance(data, Mapping) else data
    results = self._owner_dao.raw(query, data)

    # Reset the cache only once the read succeeds, so a raise leaves it as
    # it was.
    self._result_cache = None
    self._cache(results, lambda: self.raw(query, data_copy))
    return results
```

## delete

```
delete() -> int
```

Delete the matching objects from the repository.

It deletes at most `limit` objects. Call `limit(None)` first to delete every match, or up to 10,000 on Elasticsearch. No match raises no error.

| RETURNS | DESCRIPTION                    |
| ------- | ------------------------------ |
| `int`   | The number of objects deleted. |

| RAISES              | DESCRIPTION                           |
| ------------------- | ------------------------------------- |
| `NotSupportedError` | The QuerySet has an only() selection. |

Source code in `src/protean/core/queryset.py`

```
def delete(self) -> int:
    """Delete the matching objects from the repository.

    It deletes at most ``limit`` objects. Call ``limit(None)`` first to
    delete every match, or up to 10,000 on Elasticsearch. No match raises
    no error.

    Returns:
        The number of objects deleted.

    Raises:
        NotSupportedError: The QuerySet has an ``only()`` selection.
    """
    self._reject_if_projected("delete")

    deleted_item_count = 0

    items = self.all()

    for item in items:
        self._owner_dao.delete(item)
        deleted_item_count += 1

    return deleted_item_count
```

______________________________________________________________________

## ResultSet

The value that `QuerySet.all()` returns. `bool()` is true when the current page has items, `iter()` goes over those items, and `len()` counts them. `total` counts every match across all pages.

The results of a DAO query, with pagination details.

DAO query operations return a `ResultSet`, so the adapter's own data structures stay out of the domain layer.

| PARAMETER | DESCRIPTION                                                       |
| --------- | ----------------------------------------------------------------- |
| `offset`  | The number of records skipped, counted from zero. **TYPE:** `int` |
| `limit`   | The most records fetched. None means no limit. **TYPE:** \`int    |
| `total`   | The number of records that match the query. **TYPE:** `int`       |
| `items`   | The fetched records. **TYPE:** `list[Any]`                        |

Source code in `src/protean/core/queryset.py`

```
def __init__(
    self, offset: int, limit: int | None, total: int, items: list[Any]
) -> None:
    self.offset = offset
    self.limit = limit
    self.total = total
    self.items = items
```

## has_prev

```
has_prev: bool
```

`True` when this page has items and starts after the first item (`offset > 0`).

## has_next

```
has_next: bool
```

`True` when more pages exist after the current one.

## page

```
page: int
```

The current page number, counted from 1. It is 1 when `limit` is `None`.

## page_size

```
page_size: int | None
```

The number of items per page, the same as `limit`. `None` means no limit.

## total_pages

```
total_pages: int
```

The number of pages: 0 when nothing matches, and 1 when `limit` is `None`.

## first

```
first: Any | None
```

The first item, or `None` when there are no items.

## last

```
last: Any | None
```

The last item, or `None` when there are no items.

## to_dict

```
to_dict() -> dict[str, Any]
```

Return the items and their pagination details as a dict.

Source code in `src/protean/core/queryset.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the items and their pagination details as a dict."""
    return {
        "offset": self.offset,
        "limit": self.limit,
        "total": self.total,
        "page": self.page,
        "page_size": self.page_size,
        "total_pages": self.total_pages,
        "has_next": self.has_next,
        "has_prev": self.has_prev,
        "items": self.items,
    }
```

______________________________________________________________________

## Lookups

A filter key is a field name, or a field name, two underscores and a lookup, such as `age__gte`. A field name alone means `exact`.

| Lookup       | Matches a record whose field                                                                          |
| ------------ | ----------------------------------------------------------------------------------------------------- |
| `exact`      | equals the value                                                                                      |
| `iexact`     | equals the text, in any letter case                                                                   |
| `contains`   | contains the text. On a list or set field, holds every item in the given list                         |
| `icontains`  | contains the text, in any letter case                                                                 |
| `startswith` | starts with the text                                                                                  |
| `endswith`   | ends with the text                                                                                    |
| `gt`         | is greater than the value                                                                             |
| `gte`        | is greater than or equal to the value                                                                 |
| `lt`         | is less than the value                                                                                |
| `lte`        | is less than or equal to the value                                                                    |
| `in`         | equals one of the values in the given list                                                            |
| `isnull`     | is empty for `True`, or has a value for `False`. On Elasticsearch, an empty list also counts as empty |
| `any`        | is a list or set that holds any of the given values. On PostgreSQL, takes one value                   |
| `overlap`    | is a list or set that shares an item with the given list                                              |

[Lookup support across adapters](https://docs.proteanhq.com/dev/concepts/internals/query-system/#lookup-support-across-adapters) states which database runs each lookup, and lists the values that `any` and `overlap` miss on Elasticsearch. A lookup that the database does not register raises `NotImplementedError`. A lookup on a field type that it does not fit can raise another error, such as `AttributeError` for `any` on a text field of a SQL database.

`icontains` on a list or set field raises no error on the memory adapter, SQLite, MySQL and MariaDB. It searches the text of the whole collection, so it can match part of an item.

On PostgreSQL, `any` with a list matches no record and raises no error. Use `overlap` to pass a list.

Use `isnull` to find an empty field. `exact` with `None` finds nothing on the memory adapter, and raises `DatabaseError` on Elasticsearch.

`in` takes a list, a tuple or a set. A single value, such as a string, raises `AssertionError` on SQL databases and Elasticsearch. On a list or set field, it raises `IncorrectUsageError` on every database.

`None` in the list matches no record on the memory adapter and SQL databases. On Elasticsearch, it raises `DatabaseError` when the query loads records.

### Wildcards in a text lookup

Protean passes some characters of the text to the database as wildcards:

| Database           | Lookups                                                     | Wildcards                                               |
| ------------------ | ----------------------------------------------------------- | ------------------------------------------------------- |
| Every SQL database | `iexact`, `contains`, `icontains`, `startswith`, `endswith` | `%` matches any text, and `_` matches any one character |
| Elasticsearch      | `contains`, `icontains`, `startswith`, `endswith`           | `*` matches any text, and `?` matches any one character |

On SQLite, `name__iexact="alpha_1"` matches `alpha_1` and `alphaX1`. SQL Server also reads `[` as the start of a set of characters, such as `[a-c]`. The memory adapter compares each character as it is.

### List and set fields

`exact` takes a collection and compares the whole of it. `in` takes a list of collections. `tags=["a", "b"]` matches a record whose `tags` is `["a", "b"]`. `tags__in=[["a", "b"], []]` matches that record and a record whose `tags` is empty.

- On a list field, the order of the items and repeated items count.
- On a set field, neither counts, and a filter takes a set, a list or a tuple.
- An empty collection matches an empty one and never matches `None`.
- A single item, such as `tags="a"` or `tags__in=["a", "b"]`, raises `IncorrectUsageError`.
- `exact` also takes `None` or an `F` column reference on the databases that can compare them.

`contains` takes a list or a tuple with at least one item, or an `F` column reference. `tags__contains=["a", "b"]` matches a record whose `tags` holds both items. Any other value, such as `tags__contains="a"`, raises `IncorrectUsageError`. So does a list that holds a list or `None`. On a field with no item type, such as `list[Any]`, `contains` raises `NotImplementedError` for every value.

### Values that a JSON comparison misses

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON. On these databases, `exact` and `in` find no record for some values that Python calls equal:

| Stored value                                                                                                                                     | Filter value with no match                 | Databases                          |
| ------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------ | ---------------------------------- |
| A dict, in a dict field or inside a list                                                                                                         | A dict with the same keys in another order | SQLite, MariaDB, SQL Server        |
| `[1.0, 2.0]` in a `list[float]` field                                                                                                            | `[1, 2]`                                   | SQLite, MariaDB, SQL Server        |
| `Decimal("10.50")` inside a list or a dict                                                                                                       | `Decimal("10.5")` there                    | SQLite, MySQL, MariaDB, SQL Server |
| A `datetime` in a `dict[str, datetime]` field that skips the [UTC rule](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime) | The same instant with another UTC offset   | SQLite, MySQL, MariaDB, SQL Server |

______________________________________________________________________

## Record

The read-only value type returned by [`QuerySet.only()`](#protean.core.queryset.QuerySet.only). A `Record` carries a projected subset of a single result's fields. It is not a domain entity: it has no behavior, runs no invariants, and cannot be persisted.

A read-only selection of fields from one result.

QuerySet.only returns records instead of domain entities. A `Record` is not a domain entity. It has no behavior, runs no invariants and cannot be persisted. It carries a subset of column values on read-optimized paths, such as counts, cleanups and statistics. It avoids the cost of a full entity and gives none of an entity's validity guarantees. `only()` returns no aggregate, so it cannot produce a partly valid one.

Read a selected value by attribute (`record.status`) or by key (`record["status"]`, `record["ship__city"]`). Reading a field that was not selected raises `AttributeError` or `KeyError`. A field that was not selected therefore never reads as `None`.

| PARAMETER     | DESCRIPTION                                                                            |
| ------------- | -------------------------------------------------------------------------------------- |
| `entity_name` | The name of the entity class the record comes from. **TYPE:** `str`                    |
| `data`        | The selected values by the domain name the caller selected. **TYPE:** `dict[str, Any]` |

Source code in `src/protean/core/queryset.py`

```
def __init__(self, entity_name: str, data: dict[str, Any]) -> None:
    object.__setattr__(self, "_entity_name", entity_name)
    object.__setattr__(self, "_data", dict(data))
```

## keys

```
keys() -> KeysView[str]
```

Return the selected field names.

Source code in `src/protean/core/queryset.py`

```
def keys(self) -> KeysView[str]:
    """Return the selected field names."""
    return self._data.keys()
```

## to_dict

```
to_dict() -> dict[str, Any]
```

Return the selected values as a plain dict.

Source code in `src/protean/core/queryset.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the selected values as a plain dict."""
    return dict(self._data)
```

______________________________________________________________________

## F

A reference to another column of the same row, for use as the right-hand side of a lookup inside `filter()`/`Q` (e.g. `filter(retry_count__lt=F("max_retries"))`). The in-memory and SQLAlchemy adapters resolve `F` natively, but the Elasticsearch adapter raises `NotImplementedError` for `F`-bearing predicates. An `F` is the whole value of a lookup. An `F` inside a list, tuple, set or dict, as in `filter(retries__in=[F("cap")])`, raises `IncorrectUsageError` at any depth. See the [Retrieve Aggregates guide](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#comparing-two-fields-with-f) for usage.

Reference to another column of the same row, for use inside `Q` lookups.

A filter compares a column with a literal value or with another column of the same row::

```
query.filter(retry_count__lt=3)
query.filter(retry_count__lt=F("max_retries"))
```

Only a bare column reference is supported. Arithmetic (`F("a") + 1`), function calls (`Lower(F("email"))`), and aggregations are not supported.

The in-memory and SQLAlchemy adapters support column references. The Elasticsearch adapter raises `NotImplementedError` for any predicate with a column reference.

| PARAMETER | DESCRIPTION                                                                                         |
| --------- | --------------------------------------------------------------------------------------------------- |
| `name`    | The domain name of the column to compare with, such as max_retries or ship\_\_city. **TYPE:** `str` |

Source code in `src/protean/utils/query.py`

```
def __init__(self, name: str) -> None:
    self.name = name
```

______________________________________________________________________

## Q

The query-criteria primitive. A `Q` object wraps one or more field lookups so they can be combined into boolean expressions and passed to `filter()` and `exclude()`. Combine `Q` objects with `&` (AND), `|` (OR), and `~` (NOT) to express conditions that keyword arguments alone cannot, for example `filter(Q(status="active") | Q(status="pending"))`. `Q` is a top-level export: `from protean import Q`.

`~Q(a=1, b=2)` leaves out only the records that meet both conditions. `exclude(a=1, b=2)` leaves out the records that meet either condition, because `exclude()` negates each positional `Q` and each keyword on its own.

Bases: `Node`

Filter condition that combines with other conditions through `&`, `|` and `~`.

| PARAMETER    | DESCRIPTION                                                                                        |
| ------------ | -------------------------------------------------------------------------------------------------- |
| `*args`      | Child conditions. **TYPE:** `Any` **DEFAULT:** `()`                                                |
| `_connector` | The connector that joins the children. When none is given, the condition uses AND. **TYPE:** \`str |
| `_negated`   | Whether the condition negates its result. **TYPE:** `bool` **DEFAULT:** `False`                    |
| `**kwargs`   | Field lookups, such as age\_\_gte=18. **TYPE:** `Any` **DEFAULT:** `{}`                            |

Source code in `src/protean/utils/query.py`

```
def __init__(
    self,
    *args: Any,
    _connector: str | None = None,
    _negated: bool = False,
    **kwargs: Any,
) -> None:
    super().__init__(
        children=[*args, *sorted(kwargs.items())],
        connector=_connector,
        negated=_negated,
    )
```

## deconstruct

```
deconstruct() -> tuple[str, tuple[Any, ...], dict[str, Any]]
```

Return the import path, args and kwargs that rebuild this condition.

Source code in `src/protean/utils/query.py`

```
def deconstruct(self) -> tuple[str, tuple[Any, ...], dict[str, Any]]:
    """Return the import path, args and kwargs that rebuild this condition."""
    path = f"{self.__class__.__module__}.{self.__class__.__name__}"
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = {}

    if len(self.children) == 1 and not isinstance(self.children[0], Q):
        child = self.children[0]
        kwargs = {child[0]: child[1]}
    else:
        args = tuple(self.children)
        if self.connector != self.default:
            kwargs = {"_connector": self.connector}
    if self.negated:
        kwargs["_negated"] = True
    return path, args, kwargs
```

### Negated conditions

`~Q(...)` and `exclude()` negate a condition. A comparison with an unset field is false on every database, so its negation is true:

- **One condition**: `~Q(country="US")` matches a record with no `country`.
- **Nested conditions**: `~(Q(country="US") & Q(age__gte=18))` matches an adult with no `country`. `~~Q(country="US")` matches the same records as `Q(country="US")`.
- **`F` comparisons**: On the memory adapter and the SQL databases, `~Q(country=F("home"))` matches a record in which either field is unset. Elasticsearch raises `NotImplementedError` for an `F` comparison.
- **Value objects**: `~Q(address__city="Paris")` matches a record with no `address`.
- **`None` as the value**: On the memory adapter and the SQL databases, `exclude(country=None)` returns the records that have a `country`.
- **`None` in an `in` list**: On the memory adapter and the SQL databases, `None` matches no record. `exclude(country__in=["US", None])` returns the same records as `exclude(country__in=["US"])`.
- **`None` in a stored list**: On the memory adapter and PostgreSQL, a `None` item does not match a value such as `"x"`. `exclude(tags__any="x")` returns a record whose `tags` is `["a", None]`.
- **`isnull`**: `exclude(country__isnull=True)` returns the records that have a `country`.

`exclude(country="US").filter(country__isnull=False)` returns only records with a `country`.

Two results differ on a `dict` or list field that [stores `None` as JSON `null`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#none-in-a-json-list):

- **Tests for `None`**: `filter(settings__isnull=False)` and `exclude(settings=None)` also return the records with no `settings`.
- **`F` comparisons of two such fields**: On SQLite, MySQL and MariaDB, a record in which both fields hold `None` matches `filter(settings=F("defaults"))`, because the database finds the two JSON values equal. `exclude(settings=F("defaults"))` returns the record too.

`exclude()` with two conditions drops a record that matches either one. `exclude(country="US", age=30)` drops every US record and every record with age 30. To drop only the records that match both, pass one `Q`: `exclude(Q(country="US") & Q(age=30))`.

`exclude(country__in=[])` drops nothing.

______________________________________________________________________

## Cross-adapter conformance

The [conformance test suite](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md) holds every built-in adapter to the same behaviour for these query-API primitives. Each primitive's tests require capability flags. An adapter that declares those flags must pass the tests. See [ADR-0023](https://docs.proteanhq.com/dev/adr/0023-query-api-conformance-contract-and-capability-tiers/index.md) for the rationale.

| Primitive                            | Required flags                                  | Adapters that must pass       |
| ------------------------------------ | ----------------------------------------------- | ----------------------------- |
| `count()`                            | `CRUD`, `FILTER`                                | all (including Elasticsearch) |
| `only()` projection                  | `CRUD`, `FILTER`, `ORDERING`                    | all                           |
| `isnull` lookup                      | `CRUD`, `FILTER`                                | all                           |
| `lt` / `lte` lookups                 | `CRUD`, `FILTER`                                | all                           |
| `delete_top` bounded delete          | `CRUD`, `FILTER`, `BULK_OPERATIONS`, `ORDERING` | all                           |
| `F()` column comparison              | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`      | in-memory + SQL               |
| `claim` correctness                  | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`      | in-memory + SQL               |
| `claim` no-double-claim (concurrent) | `TRANSACTIONS`                                  | SQL only                      |

`F()` and `claim` need a transaction flag because Elasticsearch does not support them: it raises `NotImplementedError` for `F`-bearing predicates, and its document-versioning makes it unsuitable as a concurrent claim store.
