# Memory Provider

The Memory provider is an in-memory database adapter that stores data in Python dictionaries. It is the default provider in Protean and requires no external dependencies.

## Overview

The Memory provider is designed for:

- **Development environments** where simplicity and speed are key
- **Testing scenarios** where deterministic behavior is required
- **Prototyping** when you want to defer technology decisions
- **CI pipelines** that should run without external services

The Memory provider stores data using Python dictionaries protected by threading locks:

- Records are kept in `defaultdict(dict)` keyed by the `schema_name` of the database model, or by the schema name of the element when the model sets none
- Thread-safe access via `Lock` for concurrent operations
- All data is lost when the process terminates

Because it is the default provider, no configuration is needed at all: a fresh domain uses the Memory provider automatically.

## Configuration

```
[databases.default]
provider = "memory"
```

### Configuration Options

| Option     | Default  | Description                                |
| ---------- | -------- | ------------------------------------------ |
| `provider` | Required | Must be `"memory"` for the Memory provider |

No other options are needed. There is no connection URI, no pool size, no schema, just `provider = "memory"`.

## Capabilities

The Memory provider supports the following capabilities:

- **CRUD**: Create, Read, Update, Delete single records
- **FILTER**: Query/filter records with lookup criteria
- **BULK_OPERATIONS**: `update_all()`, `delete_all()`
- **ORDERING**: Server-side ordering of results
- **SIMULATED_TRANSACTIONS**: Copy-on-write UoW semantics
- **OPTIMISTIC_LOCKING**: Version-based concurrency control
- **RAW_QUERIES**: JSON-string query criteria
- **TRANSACTIONS**: No real database-level atomicity
- **SCHEMA_MANAGEMENT**: No tables or indices to manage
- **CONNECTION_POOLING**: No external connections
- **SCHEMA_MIGRATIONS**: No schema to migrate
- **NATIVE_JSON**: No native JSON column type
- **NATIVE_ARRAY**: No native array column type
- **BOUNDED_DELETE**: Deletes up to `limit` rows in one operation, without a separate read of their ids
- **NATIVE_CLAIM**: Claims rows in one statement
- **FILTERED_CLAIM_CANDIDATES**: Leaves held rows out of a claim's candidates
- **INSERT_IF_ABSENT**: Writes a row only when no other row holds its unique key, in one atomic step

Note

The Memory provider uses **simulated transactions**, not real ones. Within a Unit of Work, changes are tracked and applied on commit, but a rollback only discards uncommitted changes. It cannot undo side effects that already happened in the Python process.

## Indexes

The memory provider accepts [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) declarations and validates them for shape at `Domain.init()`. Non-unique indexes are **advisory**, because the in-memory store performs no index-backed lookups. **Unique** indexes (`Index(..., unique=True)`), however, are **enforced**: a duplicate insert or update that violates a single-column or composite unique index raises `ValidationError`. A SQL backend rejects the duplicate at the database instead. For a field-level `unique=True`, Protean raises `ValidationError` when you save a new object, and [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique) describes the save of a changed one. NULLs are treated as distinct (PostgreSQL/SQLite semantics). Because the memory provider accepts these index declarations, you can declare the indexes your aggregates need, develop against the memory provider, and switch to a SQL backend without changing the domain.

## Raw Queries

The Memory provider supports raw queries through JSON-string criteria that are evaluated against in-memory records:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="MemoryRaw")


class User(Aggregate):
    name: str = field(max_length=50)
    age: int
    status: str = field(max_length=10, default="active")


domain.init()

with domain.domain_context():
    repo = domain.repository_for(User)
    repo.add(User(name="Ada", age=36))
    repo.add(User(name="Tim", age=17))
    repo.add(User(name="Lin", age=40, status="inactive"))

    results = domain.databases["default"].raw('{"age__gt": 21, "status": "active"}')
```

`results` holds one record, Ada's. Tim is too young and Lin is inactive.

The query string is parsed as JSON and interpreted as filter criteria using the same lookup syntax as the QuerySet API.

`raw()` reads each single quote in the query as a double quote. A query that is not valid JSON raises `DatabaseError`. On a store that has never held a record, `raw()` returns no records for any query.

The JSON query has no placeholders, so `raw(query, data)` raises `NotSupportedError` when `data` is not empty. `None` and an empty mapping run the query.

## Conflicts at commit

The memory provider compares the changes of a Unit of Work with the stored records when the Unit of Work flushes or commits. Besides a stale aggregate version, two conflicts raise `ExpectedVersionError`:

- **A changed row:** another session deleted or changed a row that `update_all()` wrote inside the Unit of Work. `claim()` writes through `update_all()`.
- **A taken key:** another session took the unique key of a row that `save_if_absent()` staged, and the aggregate of the row holds events. The Unit of Work rolls back and appends no events. When the aggregate holds no events, the commit drops the row and lists it in the session's `dropped_rows`.

A `@handle` method that opens its own Unit of Work [re-runs on this error](https://docs.proteanhq.com/dev/reference/configuration/#version-retry) under `server.version_retry`. The second run reads the change of the other session, and its `save_if_absent()` returns `None` for the taken key.

## Datetime lookups

`exact`, `in`, `lt`, `lte`, `gt`, `gte`, `any` and `overlap` compare two datetimes as UTC instants, so `12:00+00:00` equals `14:00+02:00`. A naive datetime on either side is read as UTC. `contains`, `startswith` and `endswith` compare the string form, and so does a datetime filtered with a string.

## List lookups

`any`, `overlap` and `contains` compare the items of a list or set field that holds single values of a declared type, such as `list[str]`. `contains` takes a list and matches a field that holds every item in it. An empty list raises `IncorrectUsageError`. So does a value that is not a list, a tuple or an `F` column reference.

The three lookups raise `NotImplementedError` on these fields, as they do on every adapter:

- a list with no item type, such as `list[Any]`
- a list or set whose [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list` for each item

## Limitations

- **No Persistence**: Data is lost on process restart. The Memory provider is purely ephemeral.
- **No Real Transactions**: Simulated transactions commit atomically and roll back uncommitted changes, but only within one Python process, and nothing is durable.
- **No Distribution**: All data lives in a single Python process. Cannot scale across multiple processes or machines.
- **No Schema Management**: There are no tables or indices to create or drop. `create_schema()` and `drop_schema()` are no-ops.
- **No Native JSON/Array**: Complex fields are stored as serialized Python objects, not as native database types.

## Migration Path

The Memory provider is designed to be easily replaced with production-ready providers:

```
# Development configuration (default)
[databases.default]
provider = "memory"
```

In production, switch the provider:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://user:pass@db.example.com:5432/myapp}"
```

`${DATABASE_URL|...}` reads the URI from the `DATABASE_URL` environment variable, and uses the value after `|` when it is not set.

All providers implement the same `DatabasePort` protocol, so your domain code stays the same when you switch providers. To switch, update the configuration, and Protean uses the new provider.

## Related pages

- Learn about [SQLite](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md) for local development with real SQL semantics
- Learn about [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md) for production environments
- Understand [database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities) in detail
- See the [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) pattern for running the same tests against memory and real databases
