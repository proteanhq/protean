# QuerySet

Chainable query builder for repository data access. QuerySets support
filtering, excluding, ordering, pagination, and lookup operations.

See [Retrieve Aggregates guide](../../guides/change-state/retrieve-aggregates.md)
for practical usage.

::: protean.core.queryset.QuerySet
    options:
      show_root_heading: false
      inherited_members: false

---

## ResultSet

The value that `QuerySet.all()` returns. `bool()` is true when the current page
has items, `iter()` goes over those items, and `len()` counts them. `total`
counts every match across all pages.

::: protean.core.queryset.ResultSet
    options:
      show_root_heading: false
      inherited_members: false

---

## Lookups

A filter key is a field name, or a field name, two underscores and a lookup, such as
`age__gte`. A field name alone means `exact`.

| Lookup | Matches a record whose field |
|---|---|
| `exact` | equals the value |
| `iexact` | equals the text, in any letter case |
| `contains` | contains the text. On a list or set field, holds every item in the given list |
| `icontains` | contains the text, in any letter case |
| `startswith` | starts with the text |
| `endswith` | ends with the text |
| `gt` | is greater than the value |
| `gte` | is greater than or equal to the value |
| `lt` | is less than the value |
| `lte` | is less than or equal to the value |
| `in` | equals one of the values in the given list |
| `isnull` | is empty for `True`, or has a value for `False` |
| `any` | is a list or set that holds any of the given values |
| `overlap` | is a list or set that shares an item with the given list |

[Lookup support across adapters](../../concepts/internals/query-system.md#lookup-support-across-adapters)
states which database runs each lookup. An unsupported lookup raises
`NotImplementedError`.

### List and set fields

`exact` takes a collection and compares the whole of it. `in` takes a list of
collections. `tags=["a", "b"]` matches a record whose `tags` is `["a", "b"]`.
`tags__in=[["a", "b"], []]` matches that record and a record whose `tags` is empty.

- On a list field, the order of the items and repeated items count.
- On a set field, neither counts, and a filter takes a set, a list or a tuple.
- An empty collection matches an empty one and never matches `None`.
- A single item, such as `tags="a"` or `tags__in=["a", "b"]`, raises
  `IncorrectUsageError`.
- `exact` also takes `None` or an `F` column reference on the databases that can
  compare them.

`contains` takes a list or a tuple with at least one item, or an `F` column reference.
`tags__contains=["a", "b"]` matches a record whose `tags` holds both items. Any other
value, such as `tags__contains="a"`, raises `IncorrectUsageError`. So does a list that
holds a list or `None`.

### Values that a JSON comparison misses

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON. On these
databases, `exact` and `in` find no record for some values that Python calls equal:

| Stored value | Filter value with no match | Databases |
|---|---|---|
| A dict, in a dict field or inside a list | A dict with the same keys in another order | SQLite, MariaDB, SQL Server |
| `[1.0, 2.0]` in a `list[float]` field | `[1, 2]` | SQLite, MariaDB, SQL Server |
| `Decimal("10.50")` | `Decimal("10.5")` | SQLite, MySQL, MariaDB, SQL Server |
| A `datetime` in a `dict[str, datetime]` field that skips the [UTC rule](../fields/simple-fields.md#datetime) | The same instant with another UTC offset | SQLite, MySQL, MariaDB, SQL Server |

---

## Record

The read-only value type returned by [`QuerySet.only()`](#protean.core.queryset.QuerySet.only).
A `Record` carries a projected subset of a single result's fields. It is not a
domain entity: it has no behavior, runs no invariants, and cannot be persisted.

::: protean.core.queryset.Record
    options:
      show_root_heading: false
      inherited_members: false

---

## F

A reference to another column of the same row, for use as the right-hand side
of a lookup inside `filter()`/`Q` (e.g. `filter(retry_count__lt=F("max_retries"))`).
The in-memory and SQLAlchemy adapters resolve `F` natively, but the
Elasticsearch adapter raises `NotImplementedError` for `F`-bearing predicates.
See the [Retrieve Aggregates guide](../../guides/change-state/retrieve-aggregates.md#comparing-two-fields-with-f)
for usage.

::: protean.utils.query.F
    options:
      show_root_heading: false
      inherited_members: false

---

## Q

The query-criteria primitive. A `Q` object wraps one or more field lookups so
they can be combined into boolean expressions and passed to `filter()` and
`exclude()`. Combine `Q` objects with `&` (AND), `|` (OR), and `~` (NOT) to
express conditions that keyword arguments alone cannot, for example `filter(Q(status="active") | Q(status="pending"))`. `Q` is
a top-level export: `from protean import Q`.

::: protean.utils.query.Q
    options:
      show_root_heading: false
      inherited_members: false

### Negated conditions

`~Q(...)` and `exclude()` negate a condition. The database decides what a negated
comparison does with an empty field:

- **Memory and SQL databases**: A negated comparison does not match an empty field.
  `~Q(country="US")` leaves out a record with no `country`.
  `~(Q(country="US") & Q(age__gte=18))` leaves out an adult with no `country`, because
  the database cannot tell that the adult is outside the US.
- **Elasticsearch**: A negated condition matches a document with no value for the
  field.

---

## Cross-adapter conformance

The [conformance test suite](../testing/conformance.md) holds every
built-in adapter to the same behaviour for these query-API primitives.
Each primitive's tests require capability flags. An adapter that declares
those flags must pass the tests. See
[ADR-0023](../../adr/0023-query-api-conformance-contract-and-capability-tiers.md)
for the rationale.

| Primitive | Required flags | Adapters that must pass |
|---|---|---|
| `count()` | `CRUD`, `FILTER` | all (including Elasticsearch) |
| `only()` projection | `CRUD`, `FILTER`, `ORDERING` | all |
| `isnull` lookup | `CRUD`, `FILTER` | all |
| `lt` / `lte` lookups | `CRUD`, `FILTER` | all |
| `delete_top` bounded delete | `CRUD`, `FILTER`, `BULK_OPERATIONS`, `ORDERING` | all |
| `F()` column comparison | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` | in-memory + SQL |
| `claim` correctness | `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` | in-memory + SQL |
| `claim` no-double-claim (concurrent) | `TRANSACTIONS` | SQL only |

`F()` and `claim` need a transaction flag because Elasticsearch does not
support them: it raises `NotImplementedError` for `F`-bearing predicates, and its
document-versioning makes it unsuitable as a concurrent claim store.
