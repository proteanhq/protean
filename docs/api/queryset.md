# QuerySet

Chainable query builder for repository data access. QuerySets support
filtering, excluding, ordering, pagination, and lookup operations.

See [Retrieve Aggregates guide](../guides/change-state/retrieve-aggregates.md)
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
See the [Retrieve Aggregates guide](../guides/change-state/retrieve-aggregates.md#comparing-two-fields-with-f)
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

---

## Cross-adapter conformance

The [conformance test suite](../reference/testing/conformance.md) holds every
built-in adapter to the same behaviour for these query-API primitives.
Each primitive's tests require capability flags. An adapter that declares
those flags must pass the tests. See
[ADR-0023](../adr/0023-query-api-conformance-contract-and-capability-tiers.md)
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
