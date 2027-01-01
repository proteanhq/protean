# SQLite

The SQLite provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with Python's built-in `sqlite3` module to provide a file-based relational database.

## Overview

SQLite is a good choice when you need real SQL semantics without running a separate database server. It is useful for:

- **Local development** with real transactions and SQL queries
- **Testing** when you need ACID guarantees but want to avoid Docker services
- **Single-user applications** or embedded scenarios

Because SQLite is part of the Python standard library, no additional packages are needed beyond Protean's SQLAlchemy dependency.

## Installation

SQLite support comes from Protean's SQLAlchemy integration. The `sqlite` extra installs SQLAlchemy and Alembic:

```
pip install "protean[sqlite]"
```

## Configuration

```
[databases.default]
provider = "sqlite"
database_uri = "${DATABASE_URL|sqlite:///app.db}"
```

`${DATABASE_URL|...}` reads the URI from the `DATABASE_URL` environment variable, and uses the value after `|` when it is not set.

### Configuration Options

| Option              | Default  | Description                                                       |
| ------------------- | -------- | ----------------------------------------------------------------- |
| `provider`          | Required | Must be `"sqlite"` for the SQLite provider                        |
| `database_uri`      | Required | SQLite connection string                                          |
| `null_sort_indexes` | `true`   | Build a sort index for each declared `Index` on an optional field |

### Connection String Formats

```
sqlite:///relative/path/to/file.db   # Relative path
sqlite:////absolute/path/to/file.db  # Absolute path (note four slashes)
sqlite://                             # In-memory SQLite (lost on close)
sqlite:///test.db                     # File in current directory
```

## Capabilities

The SQLite provider supports the following capabilities:

- **CRUD**: Create, Read, Update, Delete single records
- **FILTER**: Query/filter records with lookup criteria
- **BULK_OPERATIONS**: `update_all()`, `delete_all()`
- **ORDERING**: Server-side `ORDER BY` support
- **TRANSACTIONS**: Real commit/rollback atomicity
- **OPTIMISTIC_LOCKING**: Version-based concurrency control
- **RAW_QUERIES**: Execute raw SQL queries
- **SCHEMA_MANAGEMENT**: Create/drop tables
- **CONNECTION_POOLING**: SQLAlchemy connection pool management
- **SCHEMA_MIGRATIONS**: Versioned migrations through Alembic
- **SIMULATED_TRANSACTIONS**: Uses real transactions instead
- **NATIVE_JSON**: No native JSON column type (stored as text)
- **NATIVE_ARRAY**: No native array column type (stored as text). `contains`, `any` and `overlap` on a list or set field raise `NotImplementedError`
- **BOUNDED_DELETE**: Deletes up to `limit` rows in one operation, without a separate read of their ids
- **FILTERED_CLAIM_CANDIDATES**: Leaves held rows out of a claim's candidates
- **NATIVE_CLAIM**: Claims rows in one statement
- **INSERT_IF_ABSENT**: Writes a row only when no other row holds its unique key, in one atomic step

## Timestamps

A `datetime` field maps to a `DATETIME` column, which SQLite stores as text. A `datetime` column holds no UTC offset, so Protean converts each value to UTC for writes and filter comparisons. Protean reads a naive value as UTC. A load returns a UTC-aware `datetime`. A filter value in any offset then matches the same instant. Rows written before 0.18.1 hold the wall-clock time they were saved with; see [Datetimes are compared and stored as UTC](https://docs.proteanhq.com/dev/guides/migration/v0-18/#datetimes-are-compared-and-stored-as-utc) to convert them.

## Decimals

A [`Decimal`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) field is stored as text that holds the exact value. `Decimal("10.50")` is stored as `10.50` and loads as `Decimal("10.50")`. The column takes no `precision` or `scale`. The field checks both numbers. A [custom model](#sqlalchemy-model) that declares the column's type keeps that type.

The column has the collation `protean_decimal`, a function that compares two texts as numbers. The SQLite database provider registers it on each connection it opens. With it, `order_by()` sorts by number, `exact`, `in`, `gt`, `gte`, `lt` and `lte` compare numbers, and `10.5` matches a stored `10.50`. A `unique=True` field that holds `1.0` refuses `1.00`.

`iexact`, `contains`, `icontains`, `startswith` and `endswith` search the stored text. `iexact="10.5"` does not match a stored `10.50`.

SQLite computes arithmetic on the column, such as `total + 1` in a SQLAlchemy expression, as a float. A result with more than about 15 digits is rounded. A query that selects the result also rounds it to 10 decimal places, so `total + 0` on a stored `0.000000000001` returns `0E-10`. A result that `update_all()` writes to the column, or that a filter compares, does not have the 10-place limit.

A raw SQL query returns the stored text. `total < 100` compares numbers. The result of a function, such as `coalesce(total, 0)`, is text without the collation. SQLite sorts text after every number, so `coalesce(total, 0) < 100` finds no row that has a total. To compare the result as a number, name the collation: `coalesce(total, '0') COLLATE protean_decimal < '100'`.

SQLite calls a Python function for each comparison in a sort. An [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) on the field speeds up sorting, because the index already holds the rows in order.

### Other tools

A tool such as the `sqlite3` shell opens a connection without the collation. It can read the column. A statement that compares values of the column fails with `no such collation sequence: protean_decimal`, and so does one that checks or rebuilds the whole database. Examples:

- A query that sorts, groups or removes duplicates by the column, takes its `min()` or `max()`, or joins on it.
- A filter that compares the column with a value, such as `=`, `>` or `IN`. A filter with `IS NULL` or `LIKE` works. A filter with `IS NOT NULL` can fail on an optional column that has an index or a unique constraint.
- An `INSERT`, a `DELETE` with a `WHERE` clause, or an `UPDATE` of the column, when the column has an index or a unique constraint.
- An `UPDATE` of another column that a partial index covers, when the index's condition reads the `Decimal` column.
- `CREATE INDEX` on the column.
- `CREATE TABLE`, when it names the collation or copies the column with `AS SELECT`.
- `ALTER TABLE` that renames the table, or renames or drops a column, when the `Decimal` column has an index.
- `REINDEX`, `ANALYZE` and `PRAGMA integrity_check`, when the `Decimal` column has an index or a unique constraint.
- `VACUUM`.

### Existing tables

A table created before 0.19 keeps its `NUMERIC` column until you [convert it](https://docs.proteanhq.com/dev/guides/migration/v0-19/#sqlite-stores-a-decimal-as-exact-text).

## Indexes

`protean db setup` creates SQLite indexes with most of the [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) options:

- Composite, descending (`desc=`), and unique (`unique=`) indexes.
- Partial indexes (`where=Q(...)`).
- Covering columns (`include=`) are **not** supported; the index is created without them and a warning is logged.

## SQLAlchemy Model

You can supply a custom SQLAlchemy Model to replace the one Protean generates internally. A custom model gives you full control of column types and constraints. The pattern is identical to [PostgreSQL models](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#sqlalchemy-model).

```
# fragment
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///test.db",
}


class User(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(sa.String(100))
    email = sa.Column(sa.String(255), unique=True)


domain.init()
```

Note

Each class attribute of the model takes the name of an attribute of the Aggregate or Entity it represents. A column stores under that attribute name unless it names another column, such as `name = sa.Column("full_name")`. See [Renaming a stored column](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

## Slow Query Detection

The SQLite provider is built on SQLAlchemy, so it emits the same structured log events as the [PostgreSQL provider](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#slow-query-detection). These are the `protean.adapters.database.sqlalchemy.slow_query` WARNING and the `protean.adapters.database.sqlalchemy.query` DEBUG events. Configure the threshold via `[logging].slow_query_threshold_ms` in `domain.toml`.

## Limitations

- **Single-Writer Concurrency**: SQLite supports only one writer at a time. A second writer waits for the first writer's commit. Outside write-ahead log (WAL) mode, a commit also waits for open reads on the file to finish. The driver waits up to its busy timeout, 5 seconds unless `connect_args` sets `timeout`. After the timeout, the write fails with `database is locked`. When the [SQL event store shares the `default` database](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#sharing-the-default-database), the store sets the busy timeout to 5 seconds and ignores `timeout`. With `connect_args = { autocommit = false }`, the driver starts a transaction before the first read. A writer that has read in its transaction and then writes while another writer holds the lock can fail at once with `database is locked`, without waiting for the busy timeout.
- **No Native JSON/Array**: Complex fields (JSON, arrays) are stored as serialized text. Queries cannot filter on nested JSON properties.
- **Not Suitable for Multi-Process Production**: SQLite is designed for single-process use. Use PostgreSQL for production deployments.
- **File Locking**: The database file must be on a local filesystem. Network filesystems (NFS, SMB) are not reliable with SQLite.

## Related pages

- Learn about [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md) for production environments
- Understand [database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities) in detail
- Learn about [custom SQLAlchemy models](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#sqlalchemy-model)
