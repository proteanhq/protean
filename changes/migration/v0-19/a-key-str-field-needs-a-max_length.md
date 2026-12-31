---
section: true
order: 160
checklist: migrate-data
---
## A key `str` field needs a `max_length`

MySQL and SQL Server refuse a key over a whole string column that has no length,
and MySQL counts four bytes for each character. Protean 0.19 keeps a domain
portable across databases, so it raises for each key `str` field with no
`max_length`:

| Declaration | Error | Write instead |
|---|---|---|
| `code: str = field(unique=True)` | `IncorrectUsageError` at registration | `code: str = field(unique=True, max_length=20)` |
| `sku: str = field(identifier=True)` | `IncorrectUsageError` at registration | `sku: str = field(identifier=True, max_length=13)` |
| `ref: str = auto(identifier=True)` on the `function` strategy | `IncorrectUsageError` at registration | `ref: str = auto(identifier=True, max_length=40)` |
| A `str` field with no `max_length` listed in the `fields` of an `Index` | `IncorrectUsageError` at `Domain.init()` | `name: str = field(max_length=100)` |
| The added `id` on the `function` strategy with the `string` identity type | `ConfigurationError` at `Domain.init()` | `id: str = field(identifier=True, max_length=N, default_factory=...)` |

The rule applies to concrete aggregates, entities and projections, event-sourced
aggregates included. It skips abstract elements, commands and events. The
identifier of a cache-backed projection needs no `max_length` unless it sets
`unique=True` or an `Index` lists it in `fields`. An `auto()` identifier annotated `str` on the `uuid`
strategy needs no `max_length`, in an `Index` or outside one, because its text
is a 36-character UUID. A column in the `include` of an `Index` needs no
`max_length`. A `str` field with `choices` counts as a `str`. When a plain mixin
annotates a `str` field that an `Index` lists, declare the field on the element
with `field(max_length=...)`. `Domain.init()`
checks each field again, so a field annotated with a type alias defined later,
or an identity strategy set after registration, raises there.

On the `function` strategy, set `N` to the longest value your identity function
returns, and pass the function as `default_factory`:

```python
# fragment
from uuid import uuid4


def next_customer_id() -> str:
    return f"CUS-{uuid4().hex[:12]}"


class Customer(Aggregate):
    id: str = field(identifier=True, max_length=16, default_factory=next_customer_id)
```

### An identifier stored as UUID text holds 36 characters

Protean stores a UUID it generates as text in 36 characters. Each identifier
below with no `max_length` raises `ValidationError` on the `uuid` strategy
when you pass it a value over 36 characters:

- the added `id`, on the `string` identity type
- an identifier declared `auto()` and annotated `str`, on the `string` and
  `uuid` identity types

An integer counts by the characters of its text, a minus sign included.
`_create_new()` runs the same check. The settings of the domain that holds the
class decide the limit, whichever domain is active. The check also covers a
cache-backed projection, and an element whose custom database model declares a
wider column.

A value that Protean loads from a database, a cache or a snapshot skips the
check. So does a value that an `@apply` handler gives to its own aggregate or to
a child of that aggregate. A projector runs the check when it builds a
projection. When a stored event gives the projection a longer identifier, a
rebuild logs the error, counts the event as skipped and continues. The rebuilt
projection lacks the changes from that event.

When your code passes longer values, declare the identifier with a
`max_length`:

```python
# fragment
class Customer(Aggregate):
    id: str = field(identifier=True, max_length=40, default_factory=next_customer_id)
```

The IR records `max_length: 36` on each identifier Protean sizes to 36, and
`protean ir check` reports a committed `.protean/ir.json` as stale. Regenerate
it with the command in the [upgrade checklist](#upgrade-checklist).
`model_json_schema()` on the class lists no `maxLength` for such an identifier.

### Identifier columns take the identifier's length

A new table stores a generated UUID identity held as text in `VARCHAR(36)`, and
a string identifier with `max_length` in a column of that length. A UUID column
has no such length. A link column on MySQL and MariaDB takes the length of the
string identifier it points to.

The databases limit the `max_length` of an identifier:

- MySQL and MariaDB hold at most 768 characters in a key column. Protean raises
  `IncorrectUsageError` for a longer identifier.
- SQL Server refuses a `VARCHAR` column over 8000 characters. A primary key
  holds at most
  [900 bytes](https://learn.microsoft.com/en-us/sql/sql-server/maximum-capacity-specifications-for-sql-server),
  and SQL Server refuses a longer value when you save it. The key of a
  nonclustered index holds at most 1700 bytes.

An existing `VARCHAR(255)` identifier column keeps working until you migrate.
`protean db check` reports the column as drift when its new length differs
from 255, and `protean db migrate` writes an `alter_column` operation that
changes it to the new length. The new length is 36 for a generated UUID stored
as text, and `n` for a string identifier with `max_length=n`. The same applies
to the MySQL and MariaDB link columns. Any other string identifier stays
`VARCHAR(255)` and shows no drift. Review the generated revision before you
apply it:

1. When every stored identifier fits the new length, keep the operations.
2. When a stored identifier runs longer, delete those operations from the
   revision, and declare the identifier with a `max_length` that fits the
   longest stored value.

On MySQL and MariaDB, check the parents of each new child table too. The link
column of a new table takes 36 characters when the parent's identifier is
generated UUID text with no `max_length`. A child of a parent stored with a
longer identifier fails at insert there. Declare the parent's identifier with a
`max_length` before you create the table.

SQL Server refuses to alter a column that a primary key, a `UNIQUE` constraint
or an index uses. In the revision, drop them before the `alter_column`
operation and add them back after it. Find the constraint names in
`sys.key_constraints`:

```sql
ALTER TABLE customer DROP CONSTRAINT <primary_key_name>;
ALTER TABLE customer DROP CONSTRAINT <unique_name>;
DROP INDEX <index_name> ON customer;
ALTER TABLE customer ALTER COLUMN id VARCHAR(36) NOT NULL;
ALTER TABLE customer ADD PRIMARY KEY (id);
ALTER TABLE customer ADD UNIQUE (id);
CREATE INDEX <index_name> ON customer (id);
```
