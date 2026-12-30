# MSSQL

The MSSQL provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with [pyodbc](https://github.com/mkleehammer/pyodbc) to talk to Microsoft SQL Server. It carries the same capability set as the PostgreSQL provider, except `NATIVE_CLAIM`, and is exercised by the same conformance tests.

## Installation

The provider needs SQLAlchemy, pyodbc, and a Microsoft ODBC driver installed on the machine:

```
pip install "protean[mssql]"
```

pyodbc is a binding, not a driver. Install [Microsoft ODBC Driver 18 for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server) separately through your operating system's package manager.

If pyodbc cannot be imported, `domain.init()` raises a `ConfigurationError` that names the extra to install. This covers a `database_uri` with pyodbc as its driver (`mssql+pyodbc://`) and one with no driver (`mssql://`). pyodbc installed without the unixODBC system library also fails to import, and `domain.init()` raises the same error. A `database_uri` that names another driver, such as `mssql+pymssql://`, goes to SQLAlchemy as written. So does a database config with a `module` key, which hands SQLAlchemy the DBAPI module to use in place of the URL's driver.

## Configuration

```
[databases.default]
provider = "mssql"
database_uri = "mssql+pyodbc://sa:${MSSQL_PASSWORD}@localhost:1433/appdb?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes&Encrypt=yes&MARS_Connection=yes"
```

| Option              | Default            | Description                                                       |
| ------------------- | ------------------ | ----------------------------------------------------------------- |
| `provider`          | Required           | Must be `"mssql"`                                                 |
| `database_uri`      | Required           | pyodbc connection string, including the `driver` query parameter  |
| `schema`            | `dbo`              | Schema that tables are created in                                 |
| `pool_size`         | SQLAlchemy default | Connections held open in the pool                                 |
| `max_overflow`      | SQLAlchemy default | Connections opened beyond `pool_size` under load                  |
| `null_sort_indexes` | `true`             | Build a sort index for each declared `Index` on an optional field |

The `driver` query parameter is required: pyodbc has no default driver, and omitting it fails at connection time rather than at `domain.init()`. `MARS_Connection=yes` lets one connection hold several active result sets. The provider needs them when a repository issues one query in the middle of iterating another.

## Capabilities

- **CRUD**: Create, read, update, delete single records.
- **FILTER**: Query and filter records with lookup criteria.
- **BULK_OPERATIONS**: `update_all()` and `delete_all()`.
- **ORDERING**: Server-side `ORDER BY`.
- **TRANSACTIONS**: Real commit and rollback atomicity.
- **OPTIMISTIC_LOCKING**: Version-based concurrency control.
- **RAW_QUERIES**: Execute raw SQL.
- **SCHEMA_MANAGEMENT**: Create and drop tables.
- **CONNECTION_POOLING**: SQLAlchemy pool management.
- **SCHEMA_MIGRATIONS**: Versioned migrations through Alembic.
- **NATIVE_JSON** and **NATIVE_ARRAY**: The provider declares both. SQL Server has no `JSON` or array column type, so the provider stores `Dict`, `List` and `set` fields as JSON text in `NVARCHAR` columns. `contains`, `any` and `overlap` on a list or set field raise `NotImplementedError`.

## Indexes

MSSQL supports some of the [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) options, and `protean db setup` creates the indexes:

- Composite, descending (`desc=`), and unique (`unique=`) indexes.
- Covering columns (`include=`), which map to SQL Server's `INCLUDE` clause.
- Partial indexes (`where=Q(...)`) are **not** supported. The index is created without the predicate and a warning is logged.

## String columns used as keys

SQL Server rejects an unbounded `VARCHAR` in a primary key or a unique constraint. Protean gives every string identifier column a length, so `String(identifier=True, max_length=None)` becomes `VARCHAR(255)`. A unique column can still have no length. When a field function such as `String()` declares that column, Protean raises `IncorrectUsageError` with the field's name as it generates the schema. For a unique field annotated `str`, [the length rule](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md) raises earlier, at registration. Without these checks, the database fails with its own message about a column being invalid as a key:

```
from enum import Enum


class User(Aggregate):
    # length is required here
    email: str | None = field(max_length=255, unique=True, default=None)
    bio: str | None = field(max_length=None, default=None)  # fine, not a key column


class CouponCode(Enum):
    SPRING = "SPRING"
    SUMMER = "SUMMER"


class Coupon(Aggregate):
    code: CouponCode = field(unique=True)  # raises: a key column with no length
```

`String()` has a default `max_length` of 255, so it is a valid key column. A field that is not the identifier and sets `max_length=None` gets a column with no length. That is fine on MSSQL as an ordinary column. Protean raises `IncorrectUsageError` when that column is `unique=True`, is a key column of a declared `Index`, or is one of the columns of a unique value object. An Enum field with `str` values takes no `max_length`, so it cannot be a key column.

A `bytes` field maps to `VARBINARY(max)`, which SQL Server refuses as a key. Protean raises `IncorrectUsageError` for a `bytes` field with `unique=True`, unless a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the type of the field's column. No `max_length` fits a `bytes` field, so remove the constraint or declare a `VARBINARY(n)` column for it. The check skips a declared type of any kind. SQL Server itself refuses a declared `LargeBinary` column as a key.

When a value object with two or more fields that are not `@computed` is unique, the column of each of those fields is a key column. Protean raises `IncorrectUsageError` when one of them has no bounded length. This check also reads the type that a custom database model declares.

SQL Server allows 32 columns and 1700 bytes in the key of a unique constraint. Protean checks neither limit:

- When a unique value object has more than 32 fields that are not `@computed`, creating the table fails with SQL Server's error.
- When a stored key is over 1700 bytes, the save raises `TransactionError`. The same happens for a plain unique field.

The default collation of SQL Server ignores letter case, and Protean sets no collation. A unique constraint then counts `"abc"` and `"ABC"` as equal, but the repository's check reads them as different. Saving the second value raises `TransactionError` in place of `ValidationError`. This applies to a plain unique field and to a unique value object. To store both values, declare the column with a case-sensitive collation in a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md).

SQL Server ignores trailing zero bytes when it compares two binary values, so it counts `b"hi"` and `b"hi\x00"` as equal:

- On a `VARBINARY` column that is not unique, not the primary key and not part of a unique value object, an `exact` or `in` filter compares the lengths too, and returns only the equal value. When a custom database model declares the column as `BINARY(n)` or as a `TypeDecorator`, the filter does not compare lengths.
- A unique or primary key column holds one of the two values. Protean raises `ValidationError` for the second, and an `exact` or `in` filter on the column finds the stored value for either.
- When a unique value object has two or more fields that are not `@computed`, the column of one of those fields can hold both values if the column of another differs. An `exact` or `in` filter on the column finds both for either.
- A unique `Index` over the column refuses the second value too. A filter on the column still compares the lengths.
- The `gt`, `gte`, `lt` and `lte` filters and `order_by` treat the two values as equal. These four filters fail with SQL Server's error 402 for a value longer than 8,000 bytes.

SQL Server refuses a `max` type as a key column of an index. A string field or `Text` field that has no `max_length` and is not the identifier maps to `VARCHAR(max)`, a `Dict` or `List` field maps to `NVARCHAR(max)`, and a `bytes` field maps to `VARBINARY(max)`. When a declared `Index` names such a field as a key column, Protean raises `IncorrectUsageError` with the index and the field. The model builder raises, and so does `protean schema render --indexes` for `mssql`. The model builder reads the column types of a custom database model. The renderer cannot see those types, so it skips the check for an entity with a custom model registered for `mssql` or for every database. Protean accepts the same field as an `include=` column.

With `deprecate_large_types: false` in the database config, SQLAlchemy emits `Text` as `TEXT` and `LargeBinary` as `IMAGE` at any length. Protean refuses those as key columns too, along with `NTEXT` and `XML`. SQL Server also refuses `TEXT`, `NTEXT` and `IMAGE` as `include=` columns. An `IMAGE` column stores and loads a `bytes` field, and an `exact` or `in` filter on the column fails with SQL Server's error 402.

## Decimal columns

A `Decimal` field maps to `NUMERIC(precision, scale)`. SQL Server reads a `NUMERIC` column with no precision as `NUMERIC(18, 0)` and rounds each value to a whole number. So Protean raises `IncorrectUsageError` when it builds the model of an element with a [`Decimal`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) field that sets neither `precision` nor `scale`. The check covers a link to a `Decimal` identifier and each value object field that has a column of its own. A value object inside another value object is stored whole in one column, and the check skips it.

Protean also refuses a union of several types that holds `Decimal` and would get an `INTEGER` column, such as `Custom(int | Decimal)`.

A list, set or dict of `Decimal` values is stored as `NVARCHAR(max)` and needs neither. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that declares the column's type keeps that type.

## Date and time columns

| Field                          | Column      |
| ------------------------------ | ----------- |
| `DateTime`                     | `DATETIME2` |
| `Date`                         | `DATE`      |
| annotated `datetime.time`      | `TIME`      |
| annotated `datetime.timedelta` | `DATETIME2` |

SQL Server's `DATETIME` rounds to increments of about 3 milliseconds: the last digit of the milliseconds becomes 0, 3 or 7, so `.125` is stored as `.127`. Protean writes microsecond-precision timestamps, so two values written less than 3 ms apart could read back equal, and a value read back could differ from the one written. `DATETIME2` keeps 100-nanosecond steps, so every `DateTime` column Protean generates uses it. A `datetime.timedelta` field also uses `DATETIME2`, which holds the duration as an offset from 1970-01-01.

A table created before 0.19 keeps its `DATETIME` columns, because Protean does not change an existing table. See [SQL Server stores `DateTime` as `DATETIME2`](https://docs.proteanhq.com/dev/reference/migration/v0-19/#sql-server-stores-datetime-as-datetime2) for the statements that convert them.

Because a `DATETIME2` column holds no UTC offset, Protean converts each value to UTC on write and in filter comparisons. Protean reads a naive value as UTC. A load returns a UTC-aware `datetime`. A filter value in any offset then matches the same instant. Rows written before 0.18.1 hold the wall-clock time they were saved with; see [Datetimes are compared and stored as UTC](https://docs.proteanhq.com/dev/reference/migration/v0-18/#datetimes-are-compared-and-stored-as-utc) to convert them.

## SQLAlchemy model

You can supply a custom SQLAlchemy model in place of the one Protean generates, which gives you control over column types and constraints. The pattern is the same as for [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#sqlalchemy-model).

```
# fragment
import os

import sqlalchemy as sa
from sqlalchemy.dialects import mssql

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "mssql",
    "database_uri": os.environ.get(
        "MSSQL_URL",
        "mssql+pyodbc://sa:Protean123!@localhost:1433/master"
        "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes",
    ),
}


class User(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(mssql.NVARCHAR(100))
    email = sa.Column(mssql.NVARCHAR(255), unique=True)


domain.init()
```

Note

Each class attribute of the model takes the name of an attribute of the aggregate or entity it represents. A column stores under that attribute name unless it names another column, such as `name = sa.Column("full_name")`. See [Renaming a stored column](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

A column you declare in the model keeps the type you give it. Declare a timestamp column as `DATETIME2` (`sqlalchemy.dialects.mssql.DATETIME2`) to keep microseconds.

## Slow query detection

The provider emits the same structured `protean.adapters.database.sqlalchemy.slow_query` WARNING and `protean.adapters.database.sqlalchemy.query` DEBUG events as the [PostgreSQL provider](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#slow-query-detection). Set the threshold with `[logging].slow_query_threshold_ms` in `domain.toml`.

## Related pages

- [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md): The other full-capability relational provider.
- [Database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities): What each capability flag means.
- [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md): Declaring indexes on an aggregate.
