# QuerySet

Chainable query builder for repository data access. QuerySets support
filtering, excluding, ordering, pagination, and lookup operations.

See [Retrieve Aggregates guide](../../guides/change-state/retrieve-aggregates.md)
for practical usage.

Each call to `QuerySet.update()` or `DAO.update()` emits a `RemovedInProtean020Warning`.
Protean 0.20.0 removes both methods.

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
| `isnull` | is empty for `True`, or has a value for `False`. On Elasticsearch, an empty list also counts as empty |
| `any` | is a list or set that holds any of the given values. On PostgreSQL, takes one value |
| `overlap` | is a list or set that shares an item with the given list |

[Lookup support across adapters](../../concepts/internals/query-system.md#lookup-support-across-adapters)
states which database runs each lookup, and lists the values that `any` and `overlap`
miss on Elasticsearch. A lookup that the database does not register raises
`NotImplementedError`. A lookup on a field type that it does not fit can raise another
error, such as `AttributeError` for `any` on a text field of a SQL database.

`icontains` on a list or set field raises no error on the memory adapter, SQLite, MySQL
and MariaDB. It searches the text of the whole collection, so it can match part of an
item.

On PostgreSQL, `any` with a list matches no record and raises no error. Use `overlap` to
pass a list.

Use `isnull` to find an empty field. `exact` with `None` finds nothing on the memory
adapter, and raises `DatabaseError` on Elasticsearch.

`in` takes a list, a tuple or a set. A single value, such as a string, raises
`AssertionError` on SQL databases and Elasticsearch. On a list or set field, it raises
`IncorrectUsageError` on every database.

`None` in the list matches no record on the memory adapter and SQL databases. On
Elasticsearch, it raises `DatabaseError` when the query loads records.

### Wildcards in a text lookup

Protean passes some characters of the text to the database as wildcards:

| Database | Lookups | Wildcards |
|---|---|---|
| Every SQL database | `iexact`, `contains`, `icontains`, `startswith`, `endswith` | `%` matches any text, and `_` matches any one character |
| Elasticsearch | `contains`, `icontains`, `startswith`, `endswith` | `*` matches any text, and `?` matches any one character |

On SQLite, `name__iexact="alpha_1"` matches `alpha_1` and `alphaX1`. SQL Server also reads
`[` as the start of a set of characters, such as `[a-c]`. The memory adapter compares
each character as it is.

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
holds a list or `None`. On a field with no item type, such as `list[Any]`, `contains`
raises `NotImplementedError` for every value.

### Values that a JSON comparison misses

SQLite, MySQL, MariaDB and SQL Server store a list, a set or a dict as JSON. On these
databases, `exact` and `in` find no record for some values that Python calls equal:

| Stored value | Filter value with no match | Databases |
|---|---|---|
| A dict, in a dict field or inside a list | A dict with the same keys in another order | SQLite, MariaDB, SQL Server |
| `[1.0, 2.0]` in a `list[float]` field | `[1, 2]` | SQLite, MariaDB, SQL Server |
| `Decimal("10.50")` inside a list or a dict | `Decimal("10.5")` there | SQLite, MySQL, MariaDB, SQL Server |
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
An `F` is the whole value of a lookup. An `F` inside a list, tuple, set or dict, as in
`filter(retries__in=[F("cap")])`, raises `IncorrectUsageError` at any depth.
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

`~Q(a=1, b=2)` leaves out only the records that meet both conditions.
`exclude(a=1, b=2)` leaves out the records that meet either condition, because
`exclude()` negates each positional `Q` and each keyword on its own.

::: protean.utils.query.Q
    options:
      show_root_heading: false
      inherited_members: false

### Negated conditions

`~Q(...)` and `exclude()` negate a condition. A comparison with an unset field is false
on every database, so its negation is true:

- **One condition**: `~Q(country="US")` matches a record with no `country`.
- **Nested conditions**: `~(Q(country="US") & Q(age__gte=18))` matches an adult with no
  `country`. `~~Q(country="US")` matches the same records as `Q(country="US")`.
- **`F` comparisons**: On the memory adapter and the SQL databases,
  `~Q(country=F("home"))` matches a record in which either field is unset.
  Elasticsearch raises `NotImplementedError` for an `F` comparison.
- **Value objects**: `~Q(address__city="Paris")` matches a record with no `address`.
- **`None` as the value**: On the memory adapter and the SQL databases,
  `exclude(country=None)` returns the records that have a `country`.
- **`None` in an `in` list**: On the memory adapter and the SQL databases, `None` matches
  no record. `exclude(country__in=["US", None])` returns the same records as
  `exclude(country__in=["US"])`.
- **`None` in a stored list**: On the memory adapter and PostgreSQL, a `None` item does not
  match a value such as `"x"`. `exclude(tags__any="x")` returns a record whose
  `tags` is `["a", None]`.
- **`isnull`**: `exclude(country__isnull=True)` returns the records that have a `country`.

`exclude(country="US").filter(country__isnull=False)` returns only records with a
`country`.

Two results differ on a `dict` or list field that
[stores `None` as JSON `null`](../fields/container-fields.md#none-in-a-json-list):

- **Tests for `None`**: `filter(settings__isnull=False)` and `exclude(settings=None)` also
  return the records with no `settings`.
- **`F` comparisons of two such fields**: On SQLite, MySQL and MariaDB, a record in which
  both fields hold `None` matches `filter(settings=F("defaults"))`, because the database
  finds the two JSON values equal. `exclude(settings=F("defaults"))` returns the record
  too.

`exclude()` with two conditions drops a record that matches either one.
`exclude(country="US", age=30)` drops every US record and every record with age 30. To
drop only the records that match both, pass one `Q`:
`exclude(Q(country="US") & Q(age=30))`.

`exclude(country__in=[])` drops nothing.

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
