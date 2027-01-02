# PostgreSQL

The PostgreSQL provider uses [SQLAlchemy](https://www.sqlalchemy.org/) as its ORM to communicate with the database. It is the recommended provider for production deployments.

## Overview

PostgreSQL is a relational provider that supports the full range of database capabilities, including native JSON and array columns. It provides real ACID transactions, connection pooling, and schema management.

## Installation

```
pip install "protean[postgresql]"
```

This installs [psycopg 3](https://www.psycopg.org/psycopg3/) with its binary package (`psycopg[binary]`), which needs no build step and no system `libpq`. psycopg 3 is the default driver.

To build against your system's `libpq` instead, install `psycopg` without the binary package. See the [psycopg 3 installation guide](https://www.psycopg.org/psycopg3/docs/basic/install.html) for the prerequisites.

### Using psycopg2

The provider also supports psycopg2. Install it with its own extra:

```
pip install "protean[postgresql-psycopg2]"
```

This installs `psycopg2-binary`. Install `psycopg2` in its place to build from source. Both provide the same `psycopg2` module, so install only one. See the [psycopg2 installation guide](https://www.psycopg.org/docs/install.html).

## Configuration

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://postgres:postgres@localhost:5432/postgres}"
```

`${DATABASE_URL|...}` reads the URI from the `DATABASE_URL` environment variable, and uses the value after `|` when it is not set.

### Configuration Options

| Option         | Default  | Description                                             |
| -------------- | -------- | ------------------------------------------------------- |
| `provider`     | Required | Must be `"postgresql"` for PostgreSQL                   |
| `database_uri` | Required | Connection string (see format below)                    |
| `schema`       | `None`   | Database schema to use (e.g. `"myapp"`)                 |
| `pool_size`    | `5`      | Number of connections in the SQLAlchemy connection pool |
| `max_overflow` | `10`     | Additional connections allowed beyond `pool_size`       |

### Connection String Format

```
postgresql[+driver]://[username]:[password]@[host]:[port]/[database]

# Examples:
postgresql://postgres:postgres@localhost:5432/postgres
postgresql://user:pass@db.example.com:5432/myapp
postgresql://user:pass@db.example.com/myapp?sslmode=require
postgresql+psycopg2://user:pass@db.example.com:5432/myapp
```

### Choosing the driver

The driver comes from the URL:

| `database_uri`              | Driver                                           |
| --------------------------- | ------------------------------------------------ |
| `postgresql+psycopg://...`  | psycopg 3                                        |
| `postgresql+psycopg2://...` | psycopg2                                         |
| `postgresql://...`          | psycopg 3 if it is installed, otherwise psycopg2 |

Protean resolves the plain `postgresql://` form itself, so it means the same driver on SQLAlchemy 2.0 and 2.1. The provider logs the driver it chose as `repository.postgresql.driver_selected` at `INFO`.

If the driver a URL needs cannot be imported, `domain.init()` raises a `ConfigurationError` that names the extra to install. A URL that names a psycopg2 driver does not fall back to psycopg 3. Write the driver into the URL when you want to control which one runs.

## Capabilities

The PostgreSQL provider supports the following capabilities:

- **CRUD**: Create, Read, Update, Delete single records
- **FILTER**: Query/filter records with lookup criteria
- **BULK_OPERATIONS**: `update_all()`, `delete_all()`
- **ORDERING**: Server-side `ORDER BY` support
- **TRANSACTIONS**: Real commit/rollback ACID atomicity
- **OPTIMISTIC_LOCKING**: Version-based concurrency control
- **RAW_QUERIES**: Execute raw SQL queries
- **SCHEMA_MANAGEMENT**: Create/drop tables and indices
- **CONNECTION_POOLING**: SQLAlchemy connection pool management
- **SCHEMA_MIGRATIONS**: Versioned migrations through Alembic
- **NATIVE_JSON**: PostgreSQL `JSON` column type, for a dict field, a list that declares no item type, such as `list[Any]`, and a list or set whose [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list` for each item
- **NATIVE_ARRAY**: PostgreSQL `ARRAY` column type, for any other list or set, such as `list[str]`
- **NATIVE_CLAIM**: Claims rows in one statement
- **BOUNDED_DELETE**: Deletes up to `limit` rows in one operation, without a separate read of their ids
- **FILTERED_CLAIM_CANDIDATES**: Leaves held rows out of a claim's candidates
- **INSERT_IF_ABSENT**: Writes a row only when no other row holds its unique key, in one atomic step

PostgreSQL supports **16 of the 17 capability flags**. It does not declare `SIMULATED_TRANSACTIONS`, which is specific to the Memory provider.

## Timestamps

A `datetime` field maps to a `timestamp without time zone` column, which holds no UTC offset. Protean converts each value to UTC for writes and filter comparisons, whatever the session time zone. Protean reads a naive value as UTC. A load returns a UTC-aware `datetime`. A row written before 0.19 from an aware value, in a session outside UTC, holds that zone's local time. A row written from a naive value holds that value unchanged. [`datetime` fields hold UTC-aware values](https://docs.proteanhq.com/dev/guides/migration/v0-19/#datetime-fields-hold-utc-aware-values) shows how to convert the affected rows.

## Indexes

PostgreSQL supports every option of [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md). Declarations on an aggregate or entity are emitted as `CREATE INDEX` statements during `protean db setup`:

- Composite, descending (`desc=`), and unique (`unique=`) indexes.
- Partial indexes (`where=Q(...)`) via `CREATE INDEX … WHERE …`.
- Covering columns (`include=`) via `INCLUDE (...)`.
- Storage-specific indexes (GIN, GiST, BRIN, expression) via `Index.from_sql("postgresql", ddl)` in the `indexes` of a database model.

## Lists with no item type

PostgreSQL has no equality or ordering operator for a `JSON` column. The column of a list that declares no item type, such as `list[Any]`, is a `JSON` column, so these calls fail on it:

| Call                                                       | Result                                                                                                                    |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `exact` with a collection, `in` with a list of collections | `NotImplementedError`                                                                                                     |
| `gt`, `gte`, `lt`, `lte`, `order_by`                       | A database error                                                                                                          |
| A text lookup other than `contains`                        | A database error                                                                                                          |
| `any`, `overlap`, `contains`                               | [`NotImplementedError` on every adapter](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#list-lookups) |
| The field in the `fields` of an `Index`                    | `setup_database()` fails                                                                                                  |

Declare the item type, as in `list[str]`, to get an `ARRAY` column. A `list[str]` column takes `exact`, `in`, `gt`, `gte`, `lt`, `lte`, `order_by`, `any`, `overlap`, `contains` and an `Index`.

PostgreSQL also holds these fields as `JSON`:

- **A list or set whose [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list` for each item**: The column is `JSON`, and the calls in the table fail the same way.
- **A list of value objects**: The column is an `ARRAY` of `JSON` items. `exact` with a collection and `in` raise `NotImplementedError`. `any` and `order_by` raise a database error. `gt`, `gte`, `lt`, `lte`, `overlap` and `contains` raise one when PostgreSQL compares a stored list. `contains` first [refuses some values](https://docs.proteanhq.com/dev/reference/adapters/database/#lookups-on-list-set-and-dict-fields), such as a list that holds a dict.

## Claims in a Unit of Work

`DAO.claim()` commits before it returns when no Unit of Work is active. Inside a Unit of Work, the claim waits for the commit, and it treats the aggregates that the Unit of Work holds as follows:

- The claim returns the held instance, with `claim_fields` and the claimed `_version` written to it.
- The claim leaves out the row of a held aggregate when the stored `_version` differs from the held one.
- When an invariant refuses the claim, each held aggregate that the claim took goes back to its state from before the claim. So does each held aggregate of the same database that an invariant saved during the claim. Changes, saves and events from before the claim stay.
- A refused claim does not count as a [database write beside an event-sourced append](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#no-other-database-write-beside-an-event-sourced-append).

A claim through `repo._dao.outside_uow()` commits on its own and returns new instances.

## SQLAlchemy Model

You can supply a custom SQLAlchemy Model in place of the one that Protean generates internally, allowing you full customization.

```
# fragment
import os

import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.adapters.database.sqlalchemy import SqlalchemyModel

domain = Domain()
domain.config["databases"]["default"] = {
    "provider": "postgresql",
    "database_uri": os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
    ),
}


class Provider(Aggregate):
    name: str | None = None
    age: int | None = None


class ProviderCustomModel(DatabaseModel, part_of=Provider):
    name = sa.Column(sa.Text)
    age = sa.Column(sa.Integer)


domain.init()
with domain.domain_context():
    database_model_cls = domain.repository_for(Provider)._database_model
    assert issubclass(database_model_cls, SqlalchemyModel)
```

Note

Each class attribute of the model takes the name of an attribute of the Aggregate or Entity it represents. A column stores under that attribute name unless it names another column, such as `name = sa.Column("full_name")`. See [Renaming a stored column](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

## Raw Queries

Use the `raw()` method to execute SQL directly:

```
# fragment
import os

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "postgresql",
    "database_uri": os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
    ),
}


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)
    age: int | None = None


class UserModel(DatabaseModel, part_of=User, schema_name="users"):
    pass


domain.init()
def users_older_than(age):
    return domain.databases["default"].raw(
        "SELECT * FROM users WHERE age > :age", {"age": age}
    )
```

`users_older_than(21)` returns the matching rows. The database model sets `schema_name="users"`, so the aggregate's table is `users`.

Raw queries execute immediately in their own transaction context. Results are returned as-is from the database without entity conversion.

## Slow Query Detection

Protean installs SQLAlchemy `before_cursor_execute` / `after_cursor_execute` listeners on the engine at provider construction time and emits two structured log events per query:

- `protean.adapters.database.sqlalchemy.query` at **DEBUG** for every query (opt-in via normal level configuration).
- `protean.adapters.database.sqlalchemy.slow_query` at **WARNING** when a query exceeds the configured threshold.

Both events carry `statement`, `parameters`, `duration_ms`, and `threshold_ms`. The slow-query logger is separate so operators can route its alerts independently (e.g. to PagerDuty) while leaving the DEBUG tracing logger silent in production.

Tune the behavior via the `[logging]` section of `domain.toml`:

```
[logging]
slow_query_threshold_ms = 100    # WARN when a query exceeds this (ms)
slow_query_truncate_chars = 500  # max statement length in log events
```

Set `slow_query_threshold_ms = 0` to WARN on every query (useful during performance investigations). The `ProteanCorrelationFilter` on the root logger's handlers adds the correlation context (`correlation_id`, `causation_id`) to every record automatically.

## Limitations

- **Requires Running Server**: PostgreSQL must be installed and running as a separate service. Use `make up` to start Protean's Docker-based development services.
- **Connection Overhead**: Each connection consumes server resources. Tune `pool_size` and `max_overflow` for your workload.

## Related pages

- Learn about [database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities) in detail
- Explore [Elasticsearch](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md) for search-oriented storage
- See [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md) to support other databases
- Learn about [setting up databases for tests](https://docs.proteanhq.com/dev/patterns/setting-up-and-tearing-down-database-for-tests/index.md)
