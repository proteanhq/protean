# MySQL

The MySQL provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with [PyMySQL](https://github.com/PyMySQL/PyMySQL) to talk to MySQL and MariaDB. One provider serves both servers, and it is exercised by the same conformance tests as PostgreSQL, SQLite and MSSQL.

## Installation

```
pip install "protean[mysql]"
```

PyMySQL is written in Python, so the extra installs from a wheel everywhere and needs no `libmysqlclient` on the machine. The extra also installs `cryptography`. PyMySQL needs `cryptography` for the RSA key exchange that `caching_sha2_password` and `sha256_password` use on an unencrypted connection.

If PyMySQL cannot be imported, `domain.init()` raises a `ConfigurationError` that names the extra to install. This covers a `database_uri` that names PyMySQL (`mysql+pymysql://`, `mariadb+pymysql://`). SQLAlchemy connects a plain `mysql://` or `mariadb://` through mysqlclient, so Protean checks that URL for mysqlclient. When mysqlclient is missing, the error asks you to add `+pymysql` to the URL and install the extra. A `database_uri` that names another driver, such as `mysql+mysqldb://`, goes to SQLAlchemy as written. So does a database config with a `module` key, which hands SQLAlchemy the DBAPI module to use in place of the URL's driver.

## Configure TLS explicitly

**Do not assume the driver encrypts the connection.** Whether PyMySQL starts TLS on its own depends on the version. On `pymysql==1.1.1`, the lowest version this extra allows, a connection with no SSL options is plaintext, even if you pass `ssl={}` or `ssl_disabled=False`. A current release does negotiate TLS. Do not rely on that difference between versions.

On a plaintext connection under MySQL 8's default `caching_sha2_password`, the driver sends the password through an RSA exchange, so set the transport deliberately:

Add the CA to the database block, alongside the keys above:

```
# fragment
connect_args = { ssl_ca = "/etc/ssl/certs/mysql-ca.pem" }
```

MySQL 8 generates a CA at first start, at `/var/lib/mysql/ca.pem` on the server. Verify the connection rather than trusting the config:

```
SHOW STATUS LIKE 'Ssl_cipher';
```

An empty value means the connection is in the clear.

## Configuration

```
[databases.default]
provider = "mysql"
database_uri = "mysql+pymysql://app:${MYSQL_PASSWORD}@localhost:3306/appdb"
```

For MariaDB, use the `mariadb+pymysql://` scheme:

```
[databases.default]
provider = "mysql"
database_uri = "mariadb+pymysql://app:${MYSQL_PASSWORD}@localhost:3306/appdb"
```

| Option              | Default                 | Description                                                                                      |
| ------------------- | ----------------------- | ------------------------------------------------------------------------------------------------ |
| `provider`          | Required                | Must be `"mysql"`, for MySQL and for MariaDB                                                     |
| `database_uri`      | Required                | PyMySQL connection string                                                                        |
| `collation`         | per dialect (see below) | Default collation of created tables; must be a `utf8mb4_` collation                              |
| `pool_size`         | 5                       | Connections held open in the pool                                                                |
| `max_overflow`      | 10                      | Connections opened beyond `pool_size` under load                                                 |
| `null_sort_indexes` | `true`                  | Build a sort index for each declared `Index` on an optional field, except on MySQL before 8.0.13 |

Use the scheme that matches the server. SQLAlchemy reports the dialect as `mysql` for `mysql+pymysql://` and `mariadb` for `mariadb+pymysql://`. The provider reads the dialect name to decide how to emit table DDL. Pointing a `mysql+pymysql://` URI at a MariaDB server works, but the DDL is written for MySQL. A sort index is one case. MySQL 8.0.13 and later use a functional index. MariaDB refuses a functional index. Its sort index reads a generated column. MySQL before 8.0.13 gets no sort index. The database sorts the matching rows itself. Protean picks the MariaDB form after the dialect connects to a MariaDB server. `Domain.init()` establishes that connection.

`protean db upgrade --sql` and `protean db downgrade --sql` write SQL without connecting. With a `mysql+pymysql://` URI, Protean builds the functional index in the provider's tables, because it cannot identify MariaDB or read the MySQL server version. Use the `mariadb+pymysql://` scheme for MariaDB.

A migration carries the sort-index DDL of the server that generated it. Both commands replay the operations stored in each migration, so their output keeps that DDL whatever `null_sort_indexes` says. The migration fails on MySQL before 8.0.13 when it contains a functional index. Schema autogenerate proposes adding sort indexes after an upgrade to MySQL 8.0.13 or later. It proposes removing existing sort indexes on MySQL before 8.0.13. Set `null_sort_indexes = false` before generating migrations when they must run on MariaDB through a `mysql+pymysql://` URI or on MySQL before 8.0.13, or when one migration schema must serve MySQL environments on both sides of 8.0.13. Edit or regenerate an unapplied migration that already holds a functional index for such a server.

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
- **NATIVE_JSON**: `Dict` fields map to the `JSON` column type.
- **NATIVE_ARRAY**: MySQL has no array type. A `List` field is stored as JSON, which is what the MSSQL provider does too. `contains`, `any` and `overlap` on a list or set field raise `NotImplementedError`.
- **FILTERED_CLAIM_CANDIDATES**: Leaves held rows out of a claim's candidates.
- **NATIVE_CLAIM**: Claims rows in one statement.
- **BOUNDED_DELETE**: Deletes up to `limit` rows in one operation, without a separate read of their ids.
- **INSERT_IF_ABSENT**: Writes a row only when no other row holds its unique key, in one atomic step.

## Collation and case sensitivity

MySQL 8 defaults to `utf8mb4_0900_ai_ci` and MariaDB to `utf8mb4_uca1400_ai_ci`. Both ignore case and accents, so on a table that takes the server default, `exact`, `contains`, `startswith` and `endswith` would all match rows they should not. Every other Protean provider compares strings case-sensitively.

The provider therefore creates each table with an explicit accent- and case-sensitive collation, which every string column in the table inherits:

```
-- MySQL
CREATE TABLE person (...) CHARSET=utf8mb4 COLLATE utf8mb4_0900_as_cs
-- MariaDB
CREATE TABLE person (...) CHARSET=utf8mb4 COLLATE utf8mb4_uca1400_as_cs
```

The provider sets the collation on the table instead of on each lookup, so MySQL can still use indexes. A `COLLATE` applied to a column inside a `WHERE` clause stops the optimizer from using an index on that column, and Protean filters through these lookups constantly.

Two consequences:

- Protean sets the collation only on the tables it creates. A table created by hand, or by an earlier migration, keeps whatever collation it was given, and string lookups against it behave the way that collation says.
- MySQL and MariaDB spell the accent- and case-sensitive collation differently, so the default follows the dialect: `utf8mb4_0900_as_cs` on MySQL, `utf8mb4_uca1400_as_cs` on MariaDB. Neither name is a safe default for both. MySQL has never had a `uca1400` collation. MariaDB added the `utf8mb4_0900_*` aliases only in 11.4.5, so MariaDB 10.11 LTS and 11.4.4 refuse the MySQL name with `Unknown collation`. MySQL needs 8.0.1+ and MariaDB needs 10.10+; on anything older, set `collation = "utf8mb4_bin"`.

The charset is pinned to `utf8mb4` and is not configurable: a narrower charset cannot hold the 4-byte characters Protean stores. MySQL names a collation after its charset and rejects a mismatched pair. Protean therefore refuses a `collation` from another charset at `domain.init()` with an error that names the config key, before MySQL can refuse it at `CREATE TABLE` with its own message.

The case-insensitive lookups (`iexact`, `icontains`) are unaffected: they lower both sides of the comparison, so they keep matching every case.

The provider sets `mysql_charset`, `mysql_collate`, `mysql_engine` and `mysql_row_format` itself. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) keeps every other table kwarg it declares. The charset and the collation must match. If a model set only the charset, the table would get the provider's collation with a different character set, and MySQL rejects that pair at `CREATE TABLE`.

## Isolation level

InnoDB defaults to `REPEATABLE READ`, under which a transaction keeps reading the snapshot it opened with. [ADR-0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md) makes a Unit of Work one real database transaction and expects a read inside it to see what other transactions have committed. PostgreSQL and SQL Server behave that way at their default isolation levels. The provider therefore opens its engine at `READ COMMITTED`.

## Schema changes commit the open transaction

MySQL has no transactional DDL. A `CREATE TABLE`, `ALTER TABLE` or `DROP TABLE` commits whatever the connection has pending. `protean db setup` runs its DDL on a connection of its own, outside any Unit of Work, so ordinary use is unaffected. If you run DDL inside a Unit of Work, MySQL commits that Unit of Work's writes early, and a later rollback does not undo them.

## String columns used as keys

InnoDB caps an index key at 3072 bytes. A `utf8mb4` character takes up to four bytes, so InnoDB cannot index a `VARCHAR` beyond 768 characters in full. A primary key or a unique constraint needs a full index. Protean raises `IncorrectUsageError` naming the field at schema-generation time:

```
class User(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)  # fine
    bio: str | None = field(max_length=4000, default=None)  # fine, not a key column
    # raises: past the key limit
    token: str | None = field(max_length=1000, unique=True, default=None)
```

A `String` field with `max_length=None` becomes a `TEXT` column, because MySQL cannot create a `VARCHAR` without a length. A `TEXT` column cannot be a key column without an index prefix length either, so `unique=True` on a `String` field with `max_length=None` raises the same error. `String(identifier=True, max_length=None)` becomes `VARCHAR(255)`, which MySQL can index. MySQL stores a `ValueObjectList(..., pickled=True)` as a BLOB, which cannot be a key column without a prefix length either, so `unique=True` on one raises too. An Enum field with `str` values takes no `max_length`, so it becomes a `TEXT` column and cannot be a key column. A `bytes` field becomes a `LONGBLOB` column, so `unique=True` on one raises, and so does an `Index` over one. No `max_length` fits a `bytes` field. To use one as a key, declare a `VARBINARY(n)` column for it in a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md). For a plain unique field, the `unique=True` check skips a column whose type the model declares, whatever the type is. A model that only renames the column still raises.

The cap applies to a declared [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) too, and InnoDB measures the whole key, so a composite index is the sum of its string columns:

```
class Document(Aggregate, indexes=[Index("tenant", "slug")]):
    tenant: str | None = field(max_length=500, default=None)  # 2000 bytes
    # 2000 bytes, and 4000 together: raises
    slug: str | None = field(max_length=500, default=None)
```

Each field fits on its own; together they overrun the key.

Every column in the key counts, not only the strings. Only a string column is wide enough to reach 3072 bytes alone, but a fixed-width column next to a string near the limit can push the key past 3072 bytes. For example, `String(max_length=768)` uses exactly 3072 bytes, and `Index("slug", "rank")` with an `Integer` needs 3076 bytes. The widths are the column's storage size, measured against both servers:

| Field                                                                                                                | Column                         | Bytes          |
| -------------------------------------------------------------------------------------------------------------------- | ------------------------------ | -------------- |
| `String(max_length=n)`                                                                                               | `VARCHAR(n)`                   | `4 * n`        |
| a `TEXT`, `BLOB` or `LONGBLOB` column                                                                                | not indexable without a prefix | raises         |
| `Boolean`                                                                                                            | `TINYINT`                      | 1              |
| `Date`                                                                                                               | `DATE`                         | 3              |
| `Integer`                                                                                                            | `INT`                          | 4              |
| `Float`                                                                                                              | `FLOAT`                        | 4              |
| a `DOUBLE` or `REAL` column                                                                                          | `DOUBLE`                       | 8              |
| `DateTime`                                                                                                           | `DATETIME(6)`                  | 8              |
| annotated `datetime.time`                                                                                            | `TIME(6)`                      | 6              |
| annotated `datetime.timedelta`                                                                                       | `DATETIME(6)`                  | 8              |
| `Decimal(precision, scale)`                                                                                          | `DECIMAL`                      | 4 per 9 digits |
| A `uuid.UUID` field, a UUID identifier, or a reference to one                                                        | `CHAR(32)`                     | 128            |
| A string identifier with `max_length=n`, or a reference to one                                                       | `VARCHAR(n)`                   | `4 * n`        |
| A generated UUID identity stored as text, such as the added `id` on a `string` domain, or a reference to one         | `VARCHAR(36)`                  | 144            |
| Any other string identifier, such as `Identifier(identifier=True)` on the `function` strategy, or a reference to one | `VARCHAR(255)`                 | 1020           |
| An integer identifier, or a reference to one                                                                         | `INT`                          | 4              |

An Enum field whose member values are all `int` or all `str` is measured as a field of that value type, because its column holds the member's value.

The check counts a type missing from this table as zero bytes instead of guessing its width. So a key that goes over the limit because of such a type still gets MySQL's own error.

An index names a value object's attribute by its path (`Index("address__city")` for a `city` field on an embedded `Address`). The check measures its column the same way, from the value object's own field.

When a value object with two or more fields that are not `@computed` is unique, the columns of those fields share one constraint, and the cap applies to their total. Protean raises `IncorrectUsageError` in each of these cases:

- One column that Protean generates cannot be a key: a BLOB, a string column with no length, or a string column that is over the cap alone. The message names the column.
- A custom database model declares one of the columns with a type that the database stores as `TEXT`, a BLOB, `JSON` or a string with no length. The message names the value object field and the column.
- The widths of the columns add up to more than 3072 bytes. The message names the value object field and its columns.

The table above gives the widths. For a unique value object, the check also reads these types from a custom database model:

- A string column with a `charset` or a `collation` counts four bytes per character for `utf8mb4`, `utf16`, `utf16le` and `utf32`, three for `utf8` and `utf8mb3`, and two for `ucs2`. Every other charset counts one byte. A key that goes over the limit in another multi-byte charset, such as `gbk`, gets MySQL's own error.
- A `VARBINARY(n)` column counts `n` bytes.
- A `TypeDecorator`, or a type with a `with_variant()` for the database, counts as the type the database stores.

A key holds at most 16 columns on MySQL and 32 on MariaDB. Protean does not check this limit. When a unique value object has more fields that are not `@computed`, creating the table fails with the database's own error.

A value object with one field that is not `@computed` gets a unique column, which follows the rules of a plain unique field.

An association column holds the identity of the entity it references, so it has the type and width of that entity's identifier column. A link to `sku: str = field(identifier=True, max_length=13)` is `VARCHAR(13)`, and a link to the added `id` on a `string` domain is `VARCHAR(36)`. A UUID identifier column is `CHAR(32)` and an integer one is `INT`. An identifier of another type, such as `Date` or `DateTime`, has the width of that type. Each counts toward the key.

A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares its own columns. InnoDB applies the cap to those declared columns. So when an aggregate has a custom model, the check reads each width from the column the model declares and not from the field. A model that narrows `String(max_length=900)` to `Column(String(100))` indexes fine, and one that widens a short field past the cap raises. `protean schema render` cannot see those columns, so it skips the check for an aggregate with a custom model and leaves it to `protean db setup`.

`protean schema render --indexes` runs the same check for the `mysql` and `mariadb` dialects, so a rendered `.sql` file never carries DDL the server would reject on apply.

## Decimal columns

A `Decimal` field maps to `NUMERIC(precision, scale)`. MySQL and MariaDB read a `NUMERIC` column with no precision as `NUMERIC(10, 0)` and round each value to a whole number. So Protean raises `IncorrectUsageError` when it builds the model of an element with a [`Decimal`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) field that sets neither `precision` nor `scale`. The check covers a link to a `Decimal` identifier and each value object field that has a column of its own. A value object inside another value object is stored whole in one column, and the check skips it.

Protean also refuses a union of several types that holds `Decimal` and would get an `INTEGER` column, such as `Custom(int | Decimal)`.

A list, set or dict of `Decimal` values is stored as `JSON` and needs neither. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that declares the column's type keeps that type.

## Storage engine and row format

The provider creates tables with `ENGINE=InnoDB ROW_FORMAT=DYNAMIC` stated explicitly instead of taking the server defaults, because two of the provider's guarantees depend on these settings.

A MyISAM table is not transactional at all, and [ADR-0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md) makes the Unit of Work one real transaction. `default_storage_engine` is an operator setting, so a server set to MyISAM would give you non-transactional tables without any warning.

The 3072-byte index key limit above is the `DYNAMIC` and `COMPRESSED` figure. Under `COMPACT` or `REDUNDANT` the limit is 767 bytes. `innodb_default_row_format` is an operator setting too, so on a server with either row format the key-width guard would pass an index the server then refuses.

## Timestamps

MySQL's `DATETIME` carries zero fractional-second digits unless the column says otherwise, and drops microseconds on write without an error. Protean writes microsecond-precision timestamps, so every `DateTime` field maps to `DATETIME(6)`. A `datetime.time` field maps to `TIME(6)` for the same reason. A `datetime.timedelta` field maps to `DATETIME(6)`, which holds the duration as an offset from 1970-01-01.

A `DateTime` column holds no UTC offset, so Protean converts each value to UTC before it writes the value or compares it in a filter. Protean reads a naive value as UTC. A load returns a UTC-aware `datetime`. A filter value in any offset then matches the same instant. Rows written before 0.18.1 hold the wall-clock time they were saved with; see [Datetimes are compared and stored as UTC](https://docs.proteanhq.com/dev/reference/migration/v0-18/#datetimes-are-compared-and-stored-as-utc) to convert them.

## Indexes

MySQL supports some of the [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) options when `protean db setup` creates the indexes:

- Composite, descending (`desc=`), and unique (`unique=`) indexes.
- Partial indexes (`where=Q(...)`) are **not** supported. The index is created without the predicate and a warning is logged.
- Covering columns (`include=`) are **not** supported. The index is created without them and a warning is logged.
- A `Dict` or `List` field maps to a `JSON` column, and MySQL indexes one only through a generated column on a JSON path. Protean does not emit generated columns, so an `Index` over such a field raises `IncorrectUsageError`, as does `unique=True` on a `List` field. Index a scalar field instead. On every database, `domain.init()` refuses [`unique=True` on a dict field](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique).

`protean schema render --indexes --dialects mysql` (or `mariadb`) writes the `CREATE INDEX` statements to `.sql` files without touching a database.

## Outbox claim

The outbox claims messages through the portable path: a bounded `SELECT` followed by a guarded `UPDATE ... WHERE` per row. MySQL has `SKIP LOCKED` but no `UPDATE ... RETURNING`, so the single-statement claim PostgreSQL uses does not compile here. InnoDB re-evaluates the predicate of a guarded `UPDATE` against committed state under row-lock contention. [ADR-0013](https://docs.proteanhq.com/dev/adr/0013-optimistic-concurrency-and-claim-contract/index.md) covers why the portable path is correct on any database that does this. The cost is `1 + N` round trips instead of one. When the outbox holds back a partition key's rows (see [`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-outbox-keeps-a-key-in-order)), each candidate row with both a partition key and a stream category adds one more query. That query checks for an earlier row of the same key. The `SELECT` leaves out rows that are held, so a halted key's backlog adds no queries.

The bounded delete also takes the portable path, because MySQL rejects a `DELETE` whose subquery reads the same table. The MySQL provider does not declare `BOUNDED_DELETE` for this reason.

## SQLAlchemy model

You can supply a custom SQLAlchemy model in place of the one Protean generates, which gives you control over column types and constraints. The pattern is the same as for [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#sqlalchemy-model).

```
# fragment
import os
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Preferences")
domain.config["databases"]["default"] = {
    "provider": "mysql",
    "database_uri": os.environ.get(
        "MYSQL_URL", "mysql+pymysql://root:protean@localhost:3306/protean"
    ),
}


class User(Aggregate):
    name: str | None = field(max_length=100, default=None)
    preferences: dict[str, Any] | list[Any] = field(default_factory=dict)


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(mysql.VARCHAR(100))
    preferences = sa.Column(mysql.JSON)


domain.init()
```

Note

Each class attribute of the model takes the name of an attribute of the aggregate or entity it represents. A column stores under that attribute name unless it names another column, such as `name = sa.Column("full_name")`. See [Renaming a stored column](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

## Slow query detection

The provider emits the same structured `protean.adapters.database.sqlalchemy.slow_query` WARNING and `protean.adapters.database.sqlalchemy.query` DEBUG events as the [PostgreSQL provider](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/#slow-query-detection). Set the threshold with `[logging].slow_query_threshold_ms` in `domain.toml`.

## Related pages

- [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md): The full-capability relational provider, including native arrays.
- [MSSQL](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/index.md): The other provider that stores lists as JSON.
- [Database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities): What each capability flag means.
- [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md): Declaring indexes on an aggregate.
