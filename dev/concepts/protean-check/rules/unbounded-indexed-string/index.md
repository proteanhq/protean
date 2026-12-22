# UNBOUNDED_INDEXED_STRING

|              |                            |
| ------------ | -------------------------- |
| **Code**     | `UNBOUNDED_INDEXED_STRING` |
| **Category** | `persistence`              |
| **Level**    | `warning`                  |

## What it flags

An aggregate field that is **both** included in a declared index **and** an unbounded string. `protean check` reports one finding per flagged field per index occurrence.

A string field is *unbounded* when it carries no length bound:

- its type is `Text` (unbounded by construction), or
- its type is `String` declared with `String(max_length=None)`.

A normal `String()` defaults to `max_length=255` and is therefore bounded. It is never flagged. Non-string fields (`Integer`, `Date`, and so on) are never flagged.

## Scope and limits

The rule reads each aggregate root's own scalar fields and the indexes declared on it. It deliberately does **not** cover:

- **Abstract aggregates**: A non-instantiable base emits no table, so its declared indexes are never flagged; the concrete subclass is checked instead.
- **Other string-like types**: Only `String` and `Text` are inspected. `Identifier` and `Status` fields are string-backed and can be unbounded, but are out of scope for this rule.
- **Value-object attributes**: An index over a value object's mapped column name (for example `Index("address_street")`) is not flagged.
- **Field-level `unique=True`**: An implicit unique index created by `String(max_length=None, unique=True)` without a declared `Index` is not flagged; only fields named in a declared `Index` are read.
- **Child entities and projections**: Only the aggregate root is walked.

## Why it matters

An index over a genuinely unbounded string is not portable across the engines Protean supports:

| Engine     | Behaviour on an unbounded indexed string                                                                                                                                                                                                                                                                                                                           |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| SQL Server | **Rejects** the index; a key column cannot exceed the maximum key length, and an unbounded (`nvarchar(max)`) column cannot participate in a key. The SQL Server provider raises `IncorrectUsageError` naming the field.                                                                                                                                            |
| MySQL      | Requires an **explicit prefix length** (`INDEX (col(191))`); without one the DDL fails, and a prefix silently indexes only a leading slice of the value. InnoDB caps an index key at 3072 bytes, which is 768 `utf8mb4` characters, so the MySQL provider raises `IncorrectUsageError` naming the field rather than emitting DDL that fails or silently truncates. |
| PostgreSQL | Accepts it, but with **storage and performance overhead**, large values bloat the index and can exceed the B-tree row-size limit at runtime.                                                                                                                                                                                                                       |

Protean set `max_length` on the Outbox string fields (epic #941) for exactly this reason: most engines cannot create an index on an unbounded string. This rule detects the same mismatch mechanically, at build time, for every aggregate.

## Example

Flagged. An unbounded `Text` field is indexed:

```
from protean import Aggregate, Domain, Index
from protean.fields import Text

domain = Domain(name="app")


class Note(Aggregate, indexes=[Index("body")]):
    body = Text()  # unbounded; indexed -> UNBOUNDED_INDEXED_STRING
```

Compliant. A bounded `String` field is indexed, and the unbounded field is left out of every index:

```
class Article(Aggregate, indexes=[Index("slug")]):
    slug = String(max_length=120)  # bounded; indexed -> no finding
    body = Text()  # unbounded but not indexed -> no finding
```

## How to fix

- Give the field a bounded length (`String(max_length=N)`) sized to its domain, or
- remove it from the index if it does not need to be indexed.

## Suppressing

Suppress the rule for a single aggregate with `suppress_checks`:

```
class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body = Text()
```
