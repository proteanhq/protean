# Databases

Database adapters abstract the underlying persistence technology, allowing Protean to support various databases without changing domain or application logic. Each database adapter implements `DatabasePort` and declares the capabilities it supports.

## Overview

The Database port in Protean provides a unified interface for different database technologies. Each provider adapter implements this interface while exposing the unique features of its underlying technology. Protean ships a **memory provider** that is active by default, so you can develop and test your entire domain model without running any external services.

## Available Providers

### Memory

The `memory` provider stores data in Python dictionaries. It is the default provider and requires no external dependencies.

- **Use cases**: Development, testing, prototyping
- **Capabilities**: Basic storage, simulated transactions, optimistic locking, raw queries
- **No external dependencies required**

[Memory provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/memory/index.md)

### PostgreSQL

The `postgresql` provider uses [SQLAlchemy](https://www.sqlalchemy.org/) to communicate with PostgreSQL databases.

- **Use cases**: Production environments requiring full relational capabilities
- **Capabilities**: Full relational set including native JSON and array columns
- **Requires**: psycopg 3 (`protean[postgresql]`) or psycopg2 (`protean[postgresql-psycopg2]`)

[PostgreSQL provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md)

### SQLite

The `sqlite` provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with Python's built-in `sqlite3` module.

- **Use cases**: Local development, testing with real SQL semantics
- **Capabilities**: Full relational set (excluding native JSON and array)
- **No external dependencies required** (SQLite is part of the Python standard library)

[SQLite provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md)

### MSSQL

The `mssql` provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with [pyodbc](https://github.com/mkleehammer/pyodbc) to communicate with Microsoft SQL Server.

- **Use cases**: Production environments on SQL Server
- **Capabilities**: Full relational set, including JSON and array columns
- **Requires**: `pyodbc` and a Microsoft ODBC driver installed on the machine

[MSSQL provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/index.md)

### MySQL

The `mysql` provider uses [SQLAlchemy](https://www.sqlalchemy.org/) with [PyMySQL](https://github.com/PyMySQL/PyMySQL) to communicate with MySQL and MariaDB. One provider serves both servers.

- **Use cases**: Production environments on MySQL or MariaDB
- **Capabilities**: Full relational set plus JSON columns. MySQL has no array type, so a `list` field is stored as JSON
- **Requires**: `pymysql`, which installs from a wheel everywhere

[MySQL provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/index.md)

### Elasticsearch

The `elasticsearch` provider uses the [DSL bundled with the Elasticsearch client](https://elasticsearch-py.readthedocs.io/en/stable/dsl.html) for document store operations.

- **Use cases**: Search and analytics workloads, document-oriented storage
- **Capabilities**: Basic storage, schema management, optimistic locking
- **Requires**: `elasticsearch` (8.18 or newer, which ships `elasticsearch.dsl`)

[Elasticsearch provider reference](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md)

## Configuration

Providers are configured in your domain configuration file (`.domain.toml`, `domain.toml`, or `pyproject.toml` under `[tool.protean]`). See [Configuration files](https://docs.proteanhq.com/dev/reference/configuration/#configuration-files) for how Protean finds the file.

```
# Default database configuration (required)
[databases.default]
provider = "memory"

# Additional named databases
[databases.analytics]
provider = "elasticsearch"
database_uri = { hosts = ["${ELASTICSEARCH_HOST|http://localhost:9200}"] }

[databases.reporting]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://postgres:postgres@localhost:5432/reports}"
```

See [Environment variables](https://docs.proteanhq.com/dev/reference/configuration/#environment-variables) for the `${NAME|default}` syntax.

Each database configuration must specify:

- `provider`: The provider adapter to use (`memory`, `postgresql`, `sqlite`, `mssql`, `mysql`, `elasticsearch`, or a third-party provider name)
- Additional provider-specific options (like `database_uri` for non-memory providers)

Protean uses the `default` database unless an element names another one. When the file defines no `default` database, Protean provides one that uses the memory provider.

## Database Capabilities

Providers declare their capabilities through a flag-based system. Broker capabilities form hierarchical tiers, but database capabilities are **orthogonal**: each provider declares any subset of capabilities it supports. You can combine individual flags freely.

### Capability Flags

Capabilities are organized into five tiers, plus a group of claim and delete flags:

**Tier 1: Universal Foundation**, Every provider supports these.

| Flag              | Description                                 |
| ----------------- | ------------------------------------------- |
| `CRUD`            | Create, Read, Update, Delete single records |
| `FILTER`          | Query/filter records with lookup criteria   |
| `BULK_OPERATIONS` | `update_all()`, `delete_all()`              |
| `ORDERING`        | Server-side `ORDER BY` support              |

**Tier 2: Data Integrity**

| Flag                     | Description                                                |
| ------------------------ | ---------------------------------------------------------- |
| `TRANSACTIONS`           | Real commit/rollback atomicity (database-level ACID)       |
| `SIMULATED_TRANSACTIONS` | Commit and rollback inside the process, with no durability |
| `OPTIMISTIC_LOCKING`     | Version-based concurrency control                          |

**Tier 3: Query Power**

| Flag          | Description                                          |
| ------------- | ---------------------------------------------------- |
| `RAW_QUERIES` | Execute raw/native queries (SQL, JSON criteria, DSL) |

**Tier 4: Infrastructure**

| Flag                 | Description                                                               |
| -------------------- | ------------------------------------------------------------------------- |
| `SCHEMA_MANAGEMENT`  | Create/drop tables, indices, or storage structures                        |
| `CONNECTION_POOLING` | Connection pool management                                                |
| `SCHEMA_MIGRATIONS`  | Versioned schema migrations, kept in the folder `protean db init` creates |

**Tier 5: Type System**

| Flag           | Description                                           |
| -------------- | ----------------------------------------------------- |
| `NATIVE_JSON`  | Native JSON column support (e.g. PostgreSQL `JSON`)   |
| `NATIVE_ARRAY` | Native array column support (e.g. PostgreSQL `ARRAY`) |

**Claim, delete and insert-if-absent**

No convenience set includes these flags. Each provider declares them on its own.

| Flag                        | Description                                                                       |
| --------------------------- | --------------------------------------------------------------------------------- |
| `NATIVE_CLAIM`              | Claims rows in one statement                                                      |
| `BOUNDED_DELETE`            | Deletes up to `limit` rows in one operation, without a separate read of their ids |
| `FILTERED_CLAIM_CANDIDATES` | Leaves held rows out of a claim's candidates                                      |
| `INSERT_IF_ABSENT`          | Writes a row only when no other row holds its unique key, in one atomic step      |

### Convenience Sets

Common capability combinations are bundled as convenience sets:

| Set              | Included Flags                                                                                      |
| ---------------- | --------------------------------------------------------------------------------------------------- |
| `BASIC_STORAGE`  | CRUD, FILTER, BULK_OPERATIONS, ORDERING                                                             |
| `IN_MEMORY`      | BASIC_STORAGE, SIMULATED_TRANSACTIONS, OPTIMISTIC_LOCKING, RAW_QUERIES                              |
| `RELATIONAL`     | BASIC_STORAGE, TRANSACTIONS, OPTIMISTIC_LOCKING, RAW_QUERIES, SCHEMA_MANAGEMENT, CONNECTION_POOLING |
| `DOCUMENT_STORE` | BASIC_STORAGE, SCHEMA_MANAGEMENT, OPTIMISTIC_LOCKING                                                |

### Checking Capabilities at Runtime

You can check provider capabilities with `in` and `&` on `provider.capabilities`. `in` with one flag, or with a set of flags joined by `|`, is true when the provider declares all of them. `&` with a set of flags is true when the provider declares at least one of them:

```
from protean import Aggregate, Domain
from protean.fields import field
from protean.port.database import DatabaseCapabilities

domain = Domain(name="Capabilities")


class User(Aggregate):
    name: str = field(max_length=50)
    age: int


domain.init()

with domain.domain_context():
    domain.repository_for(User).add(User(name="Ada", age=36))
    domain.repository_for(User).add(User(name="Tim", age=17))

    # Get the default provider
    provider = domain.databases["default"]

    # Check for a single capability
    if DatabaseCapabilities.RAW_QUERIES in provider.capabilities:
        # The query language is the provider's own. The memory provider
        # takes JSON filter criteria; a SQL provider takes SQL.
        results = provider.raw('{"age__gt": 21}')

    # Check for all of multiple capabilities (AND logic)
    if (
        DatabaseCapabilities.NATIVE_JSON | DatabaseCapabilities.NATIVE_ARRAY
    ) in provider.capabilities:
        # Use native JSON and array columns
        ...

    # Check for any of multiple capabilities (OR logic)
    if provider.capabilities & (
        DatabaseCapabilities.TRANSACTIONS | DatabaseCapabilities.SIMULATED_TRANSACTIONS
    ):
        # Some form of transaction support is available
        ...
```

On the memory provider, `results` holds one record, Ada's.

Note

`QuerySet.raw()` reads through the `DAO` service's `raw()`, which checks for `RAW_QUERIES` and raises `NotSupportedError` when the provider does not declare it. A provider without its own `raw()`, such as Elasticsearch, raises `NotSupportedError` from `provider.raw()`. You only need to check capabilities explicitly when writing code that adapts its behavior based on what is available.

`domain.init()` raises `ConfigurationError` for an adapter that declares `RAW_QUERIES` and does not subclass `RawQueryDatabasePort`. The same holds for `SCHEMA_MIGRATIONS` and `SchemaMigrationDatabasePort`.

### Provider Capability Matrix

| | Memory | SQLite | PostgreSQL | MSSQL | MySQL | Elasticsearch | |— |:------:|:------:|:----------:|:-----:|:-----:|:-------------:| | CRUD | | | | | | | | FILTER | | | | | | | | BULK_OPERATIONS | | | | | | | | ORDERING | | | | | | | | TRANSACTIONS | | | | | | | | SIMULATED_TRANSACTIONS | | | | | | | | OPTIMISTIC_LOCKING | | | | | | | | RAW_QUERIES | | | | | | | | SCHEMA_MANAGEMENT | | | | | | | | CONNECTION_POOLING | | | | | | | | SCHEMA_MIGRATIONS | | | | | | | | NATIVE_JSON | | | | | | | | NATIVE_ARRAY | | | | | | | | NATIVE_CLAIM | | | | | | | | BOUNDED_DELETE | | | | | | | | FILTERED_CLAIM_CANDIDATES | | | | | | | | INSERT_IF_ABSENT | | | | | | |

## The database service

`domain.databases[name]` returns a `Database` service, which works the same way on every provider:

| Member             | What it gives                                                                                                                                                                           |
| ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config`           | The settings of the database from the domain configuration. On Elasticsearch, `database_uri` keeps the JSON string you configured.                                                      |
| `capabilities`     | The [capability flags](#capability-flags) of the provider                                                                                                                               |
| `ping()`           | Whether the database is reachable                                                                                                                                                       |
| `health()`         | A `DatabaseHealth`. Its `pool` holds `size`, `checked_out`, `overflow` and `checked_in`, and is `None` for a database without a pool or with a SQLAlchemy pool other than a `QueuePool` |
| `get_connection()` | The native handle, such as a SQLAlchemy session. `get_connection().get_bind()` returns the engine behind a session                                                                      |
| `clear()`          | Removes every record of the domain's elements from the database                                                                                                                         |

A name that is not configured raises `KeyError` on a read and on `del`.

### Work outside the Unit of Work

`dao.outside_uow()` returns a new DAO on the same provider. Each operation of the new DAO runs in its own session, which it commits and closes. The DAO you call it on still joins the active Unit of Work.

A save through the new DAO writes the row at once. The active Unit of Work keeps the instance it tracks, and its commit [does not store the events](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#the-identity-map) of the saved aggregate.

## Adapter registry

Database adapters register themselves through Python [entry points](https://packaging.python.org/en/latest/specifications/entry-points/) under the `protean.databases` group. This means third-party database adapters can be pip-installed and automatically discovered by Protean without any source code changes.

### Built-in Entry Points

Protean's built-in providers are registered in `pyproject.toml`:

```
# fragment
[project.entry-points."protean.databases"]
memory = "protean.adapters.database.memory:register"
postgresql = "protean.adapters.database.sqlalchemy:register_postgresql"
sqlite = "protean.adapters.database.sqlalchemy:register_sqlite"
mssql = "protean.adapters.database.sqlalchemy:register_mssql"
mysql = "protean.adapters.database.sqlalchemy:register_mysql"
elasticsearch = "protean.adapters.database.elasticsearch:register"
```

Each entry point maps a provider name to a `register()` function. The function is called on first access and registers the provider class path with `protean.infra.databases`, the `AdapterRegistry` for database providers. The SQLAlchemy and Elasticsearch modules import their libraries at the top. When that library is not installed, loading the entry point raises `ImportError`, and Protean skips that entry point. When SQLAlchemy is installed and no PostgreSQL driver is, the `postgresql` provider registers, and `domain.init()` raises `ConfigurationError` that names the extra to install.

Protean skips a plugin that fails to load. It logs an `ImportError` at DEBUG. For any other error it logs a WARNING that names the plugin.

### Third-Party Providers

External packages can register their own providers by adding an entry point in their `pyproject.toml`:

```
# fragment
[project.entry-points."protean.databases"]
dynamodb = "my_package:register"
```

After `pip install my-package`, the provider becomes available:

```
# fragment
[databases.default]
provider = "dynamodb"
database_uri = "dynamodb://localhost:8000"
```

[Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md) shows how to add a database adapter to Protean.

## Required Lookups

Every provider must register a minimum set of **12 standard lookups** that power Protean's filtering API. Protean checks these lookups when it first loads a provider, and raises `ConfigurationError` naming the missing lookups when the provider class lacks any of them. It raises `ConfigurationError` too when a required lookup is registered as a class that does not subclass `LookupPort`. A filter that uses a lookup the provider does not register raises `NotImplementedError`.

| Lookup       | Example                                        |
| ------------ | ---------------------------------------------- |
| `exact`      | `name='John'`                                  |
| `iexact`     | `name__iexact='john'`                          |
| `contains`   | `name__contains='oh'`                          |
| `icontains`  | `name__icontains='oh'`                         |
| `startswith` | `name__startswith='Jo'`                        |
| `endswith`   | `name__endswith='hn'`                          |
| `gt`         | `age__gt=21`                                   |
| `gte`        | `age__gte=21`                                  |
| `lt`         | `age__lt=65`                                   |
| `lte`        | `age__lte=65`                                  |
| `in`         | `status__in=['active', 'pending']`             |
| `isnull`     | `status__isnull=True` / `status__isnull=False` |

The `isnull` lookup resolves to `IS NULL` / `IS NOT NULL` predicates (or the adapter's equivalent, such as Elasticsearch's `exists` query). It is required because core framework machinery, including the outbox poll path, depends on it.

Providers may register additional lookups beyond this required set.

On a string field, `contains` matches a substring. A list, tuple or set value raises `IncorrectUsageError`. Protean does not make this check on a string field with `choices`, and the result of such a filter depends on the adapter.

## Lookups on list, set and dict fields

`contains`, `any` and `overlap` compare the items of a list or set field, such as `tags: list[str]`:

| Lookup                              | Matches a field that holds |
| ----------------------------------- | -------------------------- |
| `tags__contains=["urgent", "paid"]` | Both items                 |
| `tags__any="urgent"`                | The item                   |
| `tags__overlap=["urgent", "paid"]`  | At least one of the items  |

The memory, PostgreSQL and Elasticsearch adapters run these lookups. SQLite, MySQL, MariaDB and SQL Server store a list or set as JSON text, and the lookups raise `NotImplementedError` there.

On Elasticsearch, a list or set of strings maps to `text` by default. On that mapping, `any` and `overlap` compare the given value with single lowercase words of each item. `tags__any="urgent"` matches `["not urgent"]`, and `tags__any="Urgent"` misses `["Urgent"]`. `contains` compares whole items. The [Elasticsearch field mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) lists the item types this applies to, and the custom model that makes `any` and `overlap` compare whole items.

Some fields do not take these lookups:

- **A list with no item type, such as `list[Any]`**: They raise `NotImplementedError` on every adapter.
- **A list or set whose [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list` for each item**: They raise `NotImplementedError` on every adapter.
- **A list of value objects**: On PostgreSQL, they raise a database error when they compare a stored list. The column is an array of `JSON` items, and PostgreSQL has no equality operator for `JSON`. On Elasticsearch, `any` and `overlap` find no row, and `contains` raises `DatabaseError`. Compare the items in Python.

`contains` on a list or set field raises `IncorrectUsageError` for these values:

- a value that is not a list, a tuple or an `F` column reference, such as `"urgent"`
- an empty list
- a list that holds a list, a tuple, a set or a dict
- a list that holds `None`. Filter missing values with `isnull`.

`exact` and `in` compare the whole collection. `exact` takes one collection, and `in` takes a list of collections:

- **List**: The order of the items and repeated items count. `tags=["a", "b"]` does not match `["b", "a"]`.
- **Set**: Neither counts. The filter takes a set, a list or a tuple.
- **Empty collection**: It matches an empty collection and never `None`.
- **Single item**: `tags="a"` and `tags__in=["a", "b"]` raise `IncorrectUsageError`.

On SQLite, MySQL, MariaDB and SQL Server, `exact` and `in` find no row for some values that Python calls equal:

- SQLite, MariaDB and SQL Server compare the JSON text. A dict does not match a stored dict with the same keys in another order, in a dict field or inside a list. `[1, 2]` does not match a stored `[1.0, 2.0]`.
- On all four, `Decimal("10.5")` does not match a stored `Decimal("10.50")`.

Two databases refuse some of these filters with `NotImplementedError`:

- PostgreSQL refuses `in`, and `exact` with a value other than `None`, on a field it stores as `JSON` or as an array of `JSON` items. Examples are a dict, a list of dicts, a list of value objects and a list with no item type. A single item on a list field raises `IncorrectUsageError`.
- Elasticsearch refuses [both lookups](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#limitations) on a list or set field.

## Sort order of empty fields

`order_by()` places a field that holds `None` by the direction of the sort:

| Provider                                               | Ascending | Descending |
| ------------------------------------------------------ | --------- | ---------- |
| Memory, PostgreSQL, SQLite, MySQL, MariaDB, SQL Server | Last      | First      |
| Elasticsearch                                          | Last      | Last       |

On SQLite, MySQL, MariaDB and SQL Server, Protean adds a key to each sort on an optional field, because these databases place NULL first in ascending order. [Sort indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#sort-indexes) lets the database serve such a sort from an index.

## Operating guidance

1. **Start with in-memory, switch later**: Develop and test with the memory provider, then switch to a production database by changing configuration only.

1. **Check capabilities before using advanced features**: Not all providers support raw queries, native JSON, or native array columns.

1. **Use appropriate providers for different concerns**:

   - Memory for fast unit tests
   - SQLite for local development with real SQL
   - PostgreSQL for production
   - Elasticsearch for search-heavy read models

1. **Let Protean auto-generate database models**: Only declare a custom model as a subclass of `DatabaseModel` when you need to customize column types, indices, or other database-specific details.

1. **Monitor provider health**: Use `provider.ping()` to verify connectivity during health checks.

## Indexes

Aggregates and entities declare the indexes their query paths need with the `indexes=` option (see [Indexes](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md)). The portable subset (composite, descending, unique, and named indexes) is honored by every SQL provider; opt-in features degrade gracefully where a dialect cannot support them:

| Feature               | PostgreSQL | SQLite | SQL Server | Memory                           | Elasticsearch |
| --------------------- | ---------- | ------ | ---------- | -------------------------------- | ------------- |
| `unique`              | ✅         | ✅     | ✅         | ✅                               | —             |
| Composite / `desc`    | ✅         | ✅     | ✅         | advisory, enforced when `unique` | —             |
| Partial (`where=`)    | ✅         | ✅     | ⚠️         | advisory                         | —             |
| Covering (`include=`) | ✅         | ⚠️     | ✅         | advisory                         | —             |

⚠️ = falls back to a full index with a logged warning. The memory provider enforces a unique index that has no `where`. A save that repeats the key raises `ValidationError`, and a key with a `None` part never repeats. It validates the other declarations and does not apply them. See [Dialect support](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#dialect-support) for MySQL and for the full rules.

## Read the tables a SQL provider owns

Every SQL provider (PostgreSQL, SQLite, MSSQL, MySQL) has a `metadata` property. It returns the SQLAlchemy `MetaData` object that holds the table of every aggregate, entity and projection the provider owns. Tools such as a schema migration tool read it to compare the tables your domain declares with the tables in the database.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Tables")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


class Customer(Aggregate):
    name: str = field(max_length=50)


domain.init()

with domain.domain_context():
    provider = domain.databases["default"]
    for table in provider.metadata.sorted_tables:
        print(table.schema, table.name)  # None customer
```

The property holds:

- a table for each aggregate, entity and projection stored by this provider;
- the `outbox` table, when the domain uses the outbox;
- the `processed_message` table, when a projector or subscriber is declared with `idempotent=True`;
- the `messages` and `snapshots` tables of a [`sql` event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md) that shares this provider.

The `id` of an `outbox` or `processed_message` row is a `str` that holds a generated UUID, on every `identity_type`. Its column is `VARCHAR(36)`.

It holds no table for an event-sourced aggregate or its entities, a projection stored in a cache, an element declared with `abstract=True`, or an element assigned to another provider. A `sql` event store with its own `database_uri` keeps its tables out of it. A provider with `managed = false` has no `outbox` or `processed_message` table in it, because Protean does not create those tables on an unmanaged database.

Each table takes the schema set by the provider's `schema` key. Without the key, tables take `public` on PostgreSQL, `dbo` on MSSQL, and no schema on SQLite and MySQL.

Reading the property builds the table definitions without connecting to the database. It returns the same list after `domain.drop_database()`. Read it after `domain.init()`.

The returned object is the one the provider's models use. Do not add tables to it or remove tables from it.

## Related pages

- Configure a specific provider: [Memory](https://docs.proteanhq.com/dev/reference/adapters/database/memory/index.md), [SQLite](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md), [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md), [MSSQL](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/index.md), [Elasticsearch](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md)
- [Write a database adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md) for other technologies
- [Test adapter conformance](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md) against the generic test suite
- Learn about [repositories and persistence](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md)
