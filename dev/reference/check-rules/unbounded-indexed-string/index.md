# UNBOUNDED_INDEXED_STRING

|              |                            |
| ------------ | -------------------------- |
| **Code**     | `UNBOUNDED_INDEXED_STRING` |
| **Category** | `persistence`              |
| **Level**    | `warning`                  |

## What it flags

A string or bytes field of an aggregate that is **both** included in a declared index **and** has no `max_length`. `protean check` reports one finding per flagged field per index occurrence.

The rule flags a field whose IR type is `String` or `Bytes` and that carries no `max_length`. It skips every field that `auto()` declares. Each declaration in this list gives a field that the rule flags:

- a field annotated with an enum that has string values
- `FieldSpec(str)` with no `max_length`, including `FieldSpec(str, identifier=True)`, which the SQLAlchemy adapter stores in a column of length 255
- `payload: bytes`, which the SQLAlchemy adapter stores in a binary column with no length
- `field(converter=..., serializer=...)` when the serializer returns `bytes`

On a concrete element, `Domain.init()` raises `IncorrectUsageError` for an index key field annotated `str` with no `max_length`, such as `name: str` or `name: str | None`. `protean check` reports that error and skips the IR rules, so this rule never flags such a field. An `auto()` identifier annotated `str` on the `uuid` strategy raises nothing. This rule skips it, because its kind is `auto`.

The rule never flags a field of any other type, such as `int`, `datetime.date`, `uuid.UUID`, or an enum that has integer values.

## Scope and limits

The rule reads each aggregate root's own scalar fields and the indexes declared on it. It deliberately does **not** cover:

- **Abstract aggregates**: A non-instantiable base emits no table, so its declared indexes are never flagged; the concrete subclass is checked instead.
- **Value-object attributes**: An index over a value object's attribute (for example `Index("address__street")`) is not flagged.
- **Field-level `unique=True`**: An implicit unique index created by `token: bytes = field(unique=True)` without a declared `Index` is not flagged; only fields named in a declared `Index` are read.
- **Child entities and projections**: Only the aggregate root is walked.

## Why it matters

An index over a column with no length is not portable across the engines Protean supports:

| Engine     | Behaviour on an index over a column with no length                                                                                                                                                                                                                                                                                                                                                                                             |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SQL Server | **Rejects** the index; a key column cannot exceed the maximum key length, and an unbounded (`nvarchar(max)`) column cannot participate in a key. The SQL Server provider raises `IncorrectUsageError` naming the field, and raises it for a `bytes` field's `VARBINARY(max)` column too.                                                                                                                                                       |
| MySQL      | Requires an **explicit prefix length** (`INDEX (col(191))`); without one the DDL fails, and a prefix silently indexes only a leading slice of the value. InnoDB caps an index key at 3072 bytes, which is 768 `utf8mb4` characters, so the MySQL provider raises `IncorrectUsageError` naming the field rather than emitting DDL that fails or silently truncates. The provider raises the same error for a `bytes` field's `LONGBLOB` column. |
| PostgreSQL | Accepts it, but with **storage and performance overhead**, large values bloat the index and can exceed the B-tree row-size limit at runtime.                                                                                                                                                                                                                                                                                                   |

Protean set `max_length` on the Outbox string fields (epic #941) for exactly this reason: most engines cannot create an index on an unbounded string. This rule detects the same mismatch mechanically, at build time, for every aggregate.

## Example

Flagged. A `bytes` field is indexed:

```
from protean import Aggregate, Domain, Index

domain = Domain(name="app")


class Note(Aggregate, indexes=[Index("body")]):
    body: bytes  # no length; indexed -> UNBOUNDED_INDEXED_STRING
```

Compliant. A `str` field with a `max_length` is indexed, and the unbounded field is left out of every index:

```
class Article(Aggregate, indexes=[Index("slug")]):
    # bounded; indexed -> no finding
    slug: str | None = field(max_length=120, default=None)
    body: str | None = None  # unbounded but not indexed -> no finding
```

## How to fix

Remove the field from the index if no query needs it there.

To keep the index on a `FieldSpec(str)` field, set its `max_length`. For any other field:

1. Declare a sized column for the field in a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md), such as `VARCHAR(n)` for an enum field or `VARBINARY(n)` for a `payload: bytes` field.
1. Suppress the rule on the aggregate.

## Suppressing

Suppress the rule for a single aggregate with `suppress_checks`:

```
class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body: bytes
```
