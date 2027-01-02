# Write a Database Adapter

To add a database adapter to Protean, you implement the database Ports, register the adapter and run the database conformance suite against it. The worked example is `DelegatingDatabase`, an adapter that passes every call to the memory database. Each member forwards its call in one statement, so you can see the shape of the adapter and replace each delegate call with a call to your database's client.

______________________________________________________________________

## What does the adapter implement?

A database adapter implements four Ports, each a `typing.Protocol`:

- `DatabasePort`, in `protean.port.database`, is the Port of the database adapter itself. It holds the connection settings of one database, returns sessions and builds a DAO and a database model for each entity.
- `DAOPort`, in `protean.port.dao`, is the data access object (DAO). It reads and writes the rows of one entity class.
- `DatabaseModelPort`, in `protean.port.database`, is the database model. It converts an entity to a storage record and back.
- `LookupPort`, in `protean.port.dao`, is one comparison in a filter, such as `exact` or `icontains`.

Protean wraps the provider in its `Database` service, which `domain.databases[<name>]` returns, and wraps each DAO in its `DAO` service. Repositories and the query API call the services. The services open and end sessions and check capabilities before they call the adapter.

The provider implements these members:

- `capabilities`, a property that returns the behaviours the database supports
- `get_session`, which returns the session a Unit of Work holds
- `new_session`, which returns a new session for one standalone operation
- `commit` and `rollback`, which end a session's transaction
- `get_connection`, which returns the database's native client
- `ping` and `health`, for connection checks
- `dao_for` and `model_for`, which build the DAO and the database model of an entity
- `clear`, which deletes every record. `protean db truncate` and Protean's test fixtures call it.

`flush`, `close`, `create_schema` and `drop_schema` have defaults that do nothing. Override `flush` when the database runs a session's writes before the commit. Override `close` when the provider holds connections. Override `create_schema` and `drop_schema` when the database keeps tables or indices.

`flush_early` calls `flush` by default. The Unit of Work calls `flush` during its commit, before it appends events. `DAO.flush()` calls `flush_early`, and a save that writes an aggregate with child entities calls `DAO.flush()`. Override `flush_early` when the adapter's `flush` holds a lock of its own until the session commits. The override flushes and takes no lock that lasts past its return. Without the override, two Units of Work that flush two databases early, in opposite orders, can deadlock. An adapter that wraps another adapter forwards both members.

The provider class also sets `database_type`, a short name for the database, such as `"postgresql"`. A repository or a database model that a user registers with `database_type="..."` serves only the providers with that `database_type`. `Domain.init()` raises `ConfigurationError` when a repository or a database model names a `database_type` that no registered adapter has. An entry point in the `protean.databases` group that registered no class also counts, under its entry-point name.

The provider class also sets `database_model_class` to the base class of its database models, such as `MemoryModel`. The class is a `DatabaseModel` subclass. Protean asks it which attributes a user's database model renames, with no connection open. The database registry raises `ConfigurationError` for a provider class that leaves `database_model_class` unset.

The constructor takes `(name, domain, config)`, where `name` is the database's name in the domain configuration and `config` is its `[databases.<name>]` table. The Protocol's constructor does not store them, so the adapter sets `name`, `domain` and `config` itself.

`dao_for(entity_cls, model_cls)` returns a new DAO for the entity. The DAO's constructor takes `(provider, entity_cls, database_model_cls)` and sets those three attributes and `schema_name`, the table or index that holds the entity's rows. The DAO implements these members:

- `filter`, which returns one page of the rows that match a filter
- `count`, which counts the matching rows without fetching them
- `insert`, `update` and `delete`, which write or delete one row
- `update_all` and `delete_all`, which write to or delete every matching row
- `has_table`, which returns whether the table or index exists
- `claim_lock`, which returns the lock the portable claim and bounded delete hold while they run

Each DAO member that touches stored rows takes the session as its first argument. The DAO runs the operation in that session and leaves the session open. It never commits, rolls back or closes it. The DAO of a store with no transactions ignores the session and writes at once, as the Elasticsearch adapter does.

`model_for(entity_cls, model_cls=None)` returns the database model class for the entity. When `model_cls` is `None`, it builds a model from the entity's fields. Otherwise it adds the adapter's internals to the user's model. It caches the class for each entity. The model class subclasses the `DatabaseModel` base, importable from `protean`, and implements `from_entity`. The base implements `to_entity`, `to_records` and `stored_names`. `stored_names` returns the stored name of each attribute, keyed by domain name. Its `_entity_to_dict()` helper converts an entity to a flat dictionary for `from_entity`, keyed by stored name. The dictionary holds one key for each attribute of a value object and one for the id of each parent link. It leaves out child entities.

A model class that overrides `to_entity` builds the element with `from_dict(values, rebuild=True)`, where `values` is keyed by domain name and holds a value object as one nested value. The constructor refuses a stored `init=False` value, and it can generate an identifier that the record does not hold. See [rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode).

A DAO class receives stored names only. The `DAO` service translates the names in the criteria, the `F` references, the sort keys, the fields to read, the values to write and the `HoldBack` before it calls the adapter. So a DAO class applies each name as given.

A criteria key can carry a lookup, such as `full_name__contains`. Split it with `split_lookup_key` from `protean.utils.query`, which takes the text after the last `__` as the lookup. A stored name that holds `__` always arrives with its lookup.

Each lookup class subclasses `LookupPort`. Its constructor sets `source`, `target` and `database_model_cls`. Its `lookup_name` is the name a filter uses after `__`. The provider class subclasses `RegisterLookupMixin`, from `protean.utils.query`, before the Port. The mixin implements `get_lookup` and `get_lookups`. Its `register_lookup` class method registers a lookup class on the provider. Every provider registers the [required lookups](https://docs.proteanhq.com/dev/reference/adapters/database/#required-lookups). The database registry raises `ConfigurationError` for a provider class that lacks one of them.

A comparison with an unset field is false, so its negation is true. Your DAO class applies this rule to each negated node of the criteria, at every depth:

- `~Q(country="US")` matches a record with no `country`.
- `~Q(country=F("home"))` matches a record in which either field is unset.
- `isnull` compares with the unset field itself, so its negation is the opposite test.

A store with three-valued logic, such as a SQL database, needs a null check on a comparison inside a negation. Three kinds of condition take no check, because they test the unset field itself: `isnull`, `exact` with `None`, and a lookup that matches an unset field. When such a lookup compares with an `F` field, that second field still needs the check. A null check on the field does not cover a `None` item:

- **In the filter value**: leave `None` out of an `in` list inside a negation.
- **In a stored list**: count an unknown result of a negated `any` as false.

[Negated conditions](https://docs.proteanhq.com/dev/reference/api/queryset/#negated-conditions) lists the cases, and [ADR-0056](https://docs.proteanhq.com/dev/adr/0056-keep-records-with-an-unset-field-in-a-negated-filter/index.md) gives the reasons.

The [`DatabasePort` reference](https://docs.proteanhq.com/dev/reference/api/ports/database/index.md) lists each member's signature and what it returns or raises, for the four Ports and their sub-protocols.

### Lookups that match an unset field

On the SQL adapters, a lookup class that matches an unset field sets `null_safe = True`. The adapter then adds no null check on that field inside a negation:

```
# fragment
@SADatabase.register_lookup
class Differs(DefaultLookup):
    lookup_name = "differs"
    null_safe = True

    def as_expression(self):
        return self.process_source().is_distinct_from(self.process_target())
```

Without the attribute, `filter(country__differs="US")` and `exclude(country__differs="US")` both return a record with no `country`.

The attribute covers only the field on the left. Inside a negation, the adapter still checks an `F` field, so `exclude(country__differs=F("home"))` returns a record with no `home`. A filter outside a negation gets no check, so `filter(country__differs=F("home"))` also returns that record when it has a `country`. To leave it out of the filter, add `IS NOT NULL` on the `F` field in `as_expression()`.

## Declare capabilities

The `capabilities` property returns a `DatabaseCapabilities` flag. Each flag is a behaviour, such as `OPTIMISTIC_LOCKING`: a write with a stale version raises and writes nothing. The flags are independent, so a provider can declare any combination of them. Named sets, such as `RELATIONAL`, combine the flags most providers of one kind declare.

Some flags need a sub-protocol. A provider that declares one of these flags subclasses the sub-protocol, or its DAO class does, as this table shows:

| Flag                        | Sub-protocol                  | Subclassed by | Members                                                                                                          |
| --------------------------- | ----------------------------- | ------------- | ---------------------------------------------------------------------------------------------------------------- |
| `RAW_QUERIES`               | `RawQueryDatabasePort`        | Provider      | `raw(query, data=None)`                                                                                          |
| `RAW_QUERIES`               | `RawQueryDAOPort`             | DAO           | `raw(session, query, data=None)`                                                                                 |
| `SCHEMA_MIGRATIONS`         | `SchemaMigrationDatabasePort` | Provider      | `metadata`, `schema_migrator(directory)`                                                                         |
| `NATIVE_CLAIM`              | `NativeClaimPort`             | DAO           | `claim`. A provider that declares `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` must also supply `claim_savepoint`. |
| `FILTERED_CLAIM_CANDIDATES` | `ClaimCandidatesPort`         | DAO           | `claim_candidates`                                                                                               |
| `BOUNDED_DELETE`            | `BoundedDeletePort`           | DAO           | `delete_top`                                                                                                     |
| `INSERT_IF_ABSENT`          | `InsertIfAbsentPort`          | DAO           | `insert_if_absent`, `update_if_absent`                                                                           |

`Domain.init()` raises `ConfigurationError` when a provider declares `RAW_QUERIES` or `SCHEMA_MIGRATIONS` and does not subclass the provider's sub-protocol. The `DAO` service raises `ConfigurationError` when it is built for an entity whose DAO class does not subclass the DAO sub-protocol of a declared flag. It raises the same error when a provider declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`, and the DAO class does not override `claim_savepoint`. The override returns a context manager that opens a savepoint and rolls it back when the block raises. A database with transactions and no savepoints leaves `NATIVE_CLAIM` undeclared.

For `NATIVE_CLAIM`, `FILTERED_CLAIM_CANDIDATES`, `BOUNDED_DELETE` and `INSERT_IF_ABSENT`, the `DAO` service calls the DAO's member only when the provider declares the flag. Without the flag, the service runs a portable claim, delete or check-then-write on any database. In the check-then-write, two writers can both pass the check. A store with a unique index on the key rejects the second write with its own error. A store with no such index, such as Elasticsearch, keeps both rows.

Declare only the flags the database supports. The conformance suite runs the tests a flag gates only when the adapter declares that flag, so a flag the database does not support fails those tests.

The example's `capabilities` property, in the next section, returns the memory database's flags: `IN_MEMORY`, `BOUNDED_DELETE` and `INSERT_IF_ABSENT`. `IN_MEMORY` includes `RAW_QUERIES`, so the example subclasses `RawQueryDatabasePort`. Its `dao_for` returns the memory database's DAO, which subclasses `RawQueryDAOPort`, `BoundedDeletePort` and `InsertIfAbsentPort`. The memory database does not declare `TRANSACTIONS`, `SCHEMA_MANAGEMENT`, `CONNECTION_POOLING`, `SCHEMA_MIGRATIONS`, `NATIVE_JSON`, `NATIVE_ARRAY`, `NATIVE_CLAIM` or `FILTERED_CLAIM_CANDIDATES`, so the conformance suite skips their tests. [Database Capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities) describes every flag and which built-in provider declares it.

### Support schema migrations

The `protean db init`, `migrate`, `upgrade`, `downgrade` and `check` commands work only with a provider that declares `SCHEMA_MIGRATIONS`. `RELATIONAL` does not include the flag, so a provider adds it to the set it returns:

```
# fragment
@property
def capabilities(self) -> DatabaseCapabilities:
    return DatabaseCapabilities.RELATIONAL | DatabaseCapabilities.SCHEMA_MIGRATIONS
```

A provider that declares the flag subclasses `SchemaMigrationDatabasePort` and implements two members:

- `metadata`, a property that returns the SQLAlchemy `MetaData` holding every table the provider owns
- `schema_migrator(directory)`, which returns a `SchemaMigrator` that keeps its history in `directory`

A `SchemaMigrator`, from `protean.port.database`, has five methods:

- `init(domain_path)` creates the migrations folder. It raises `ConfigurationError` when the folder exists and is not empty.
- `migrate(message)` writes a migration from the change between the domain's tables and the database, and returns the file's path. It returns `None` and writes no file when they do not differ.
- `upgrade(revision="head", sql=False)` applies migrations up to `revision`.
- `downgrade(revision, sql=False)` reverts migrations down to `revision`.
- `check()` returns one line per difference between the database and the domain's tables, such as `add_column order.discount`. It returns an empty list when they agree, and writes nothing to the database.

With `sql=True`, `upgrade` and `downgrade` print the SQL and do not connect. `migrate`, `upgrade`, `downgrade` and `check` raise `ConfigurationError` when the migration tool reports an error. `check` also raises it when the database is not at the latest migration or cannot be read. For `SCHEMA_MIGRATIONS`, the conformance suite checks `metadata` and `init`. Test the other migrator methods in the adapter's own tests.

## Write the adapter

Protean's built-in database adapters live in `src/protean/adapters/database/`. The provider class subclasses `RegisterLookupMixin` and then `DatabasePort`, or each provider sub-protocol for the flags it declares. It sets `name`, `domain` and `config` in its constructor. The PostgreSQL provider builds its SQLAlchemy engine in the constructor, and its `get_connection()` returns a SQLAlchemy session. Each member keeps the signature the Port gives it. The example forwards every call to the memory database:

```
from collections.abc import Mapping
from typing import Any

from protean import Domain
from protean.adapters.database.memory import MemoryDatabase, MemoryModel
from protean.infra import databases
from protean.port.dao import DAOPort
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SessionProtocol,
)
from protean.utils.query import RegisterLookupMixin


class DelegatingDatabase(RegisterLookupMixin, RawQueryDatabasePort):
    """A provider that hands every operation to the memory database.

    Replace the delegate calls with calls to your database's client.
    """

    # Selects the memory database models and repositories and the raw-query
    # language. Your adapter uses its own database's name.
    database_type = "memory"
    # The base class of the provider's database models. The registry refuses a
    # provider without one. Your adapter names its own model class.
    database_model_class = MemoryModel

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        self.config = config
        # Open your database's client here
        self._delegate = MemoryDatabase(name, domain, config)

    @property
    def capabilities(self) -> DatabaseCapabilities:
        """Declare only the behaviours the database supports."""
        return self._delegate.capabilities

    # Sessions
    def get_session(self) -> SessionProtocol:
        return self._delegate.get_session()

    def new_session(self) -> SessionProtocol:
        return self._delegate.new_session()

    def commit(self, session: SessionProtocol) -> None:
        self._delegate.commit(session)

    def rollback(self, session: SessionProtocol) -> None:
        self._delegate.rollback(session)

    def flush(self, session: SessionProtocol) -> None:
        self._delegate.flush(session)

    def flush_early(self, session: SessionProtocol) -> None:
        self._delegate.flush_early(session)

    # Connection and health
    def get_connection(self) -> object:
        return self._delegate.get_connection()

    def ping(self) -> bool:
        return self._delegate.ping()

    def health(self) -> DatabaseHealth:
        return self._delegate.health()

    def close(self) -> None:
        self._delegate.close()

    # Schema
    def create_schema(self) -> None:
        self._delegate.create_schema()

    def drop_schema(self) -> None:
        self._delegate.drop_schema()

    # Data access objects and database models
    def dao_for(
        self, entity_cls: type[Any], model_cls: type[DatabaseModelPort]
    ) -> DAOPort:
        # The memory DAO subclasses the DAO Port of each flag the memory
        # database declares
        return self._delegate.dao_for(entity_cls, model_cls)

    def model_for(
        self, entity_cls: type[Any], model_cls: type[Any] | None = None
    ) -> type[DatabaseModelPort]:
        return self._delegate.model_for(entity_cls, model_cls)

    # Raw queries, for RAW_QUERIES
    def raw(self, query: Any, data: Any = None) -> Any:
        return self._delegate.raw(query, data)

    # Deletes every record, for `protean db truncate` and test runs
    def clear(self) -> None:
        self._delegate.clear()
```

The example sets `database_type = "memory"` because its delegate is the memory database. The memory database's raw queries take a JSON filter, and the raw-query tests in the conformance suite pick that query language by `database_type`. For any other `database_type`, the raw-query tests send SQL, such as `SELECT 1`. An adapter whose database does not take SQL fails those tests when it declares `RAW_QUERIES`. Your adapter sets its own database's name.

Register the lookups after the class. The database registry checks the provider class for the required lookups. The query API checks each lookup name in a filter against the provider class. The example registers the memory database's lookup classes:

```
# Register the lookups the delegate's DAO evaluates, the required ones included
for lookup in MemoryDatabase.get_lookups().values():
    DelegatingDatabase.register_lookup(lookup)
```

Your adapter defines a lookup class for each lookup name and registers it with `@YourDatabase.register_lookup` instead.

The database registry raises `ConfigurationError` when a class that subclasses the Port leaves a member abstract. It does not check that the class subclasses the Port. End the module with a typed assignment of the class to `DatabasePort`, as the built-in providers do. The example adds one to `RawQueryDatabasePort`, the sub-protocol it subclasses. When the class leaves a member abstract, mypy reports an error on these lines:

```
_PORT_CHECK: type[DatabasePort] = DelegatingDatabase
_RAW_QUERY_PORT_CHECK: type[RawQueryDatabasePort] = DelegatingDatabase
```

## Register it with an entry point

A `register()` function adds the adapter to the database registry, `protean.infra.databases`, under the name a domain configuration uses as `provider`:

```
def register() -> None:
    """Register the provider as `provider = "delegating_memory"`."""
    databases.register("delegating_memory", f"{__name__}.DelegatingDatabase")
```

Pick a name that no installed package declares in the `protean.databases` group. A class registered later under the same name replaces the earlier one.

Protean calls `register()` through an entry point in the `protean.databases` group the first time it looks up a database name. Add the entry-point line to the `[project.entry-points."protean.databases"]` table in Protean's `pyproject.toml`:

```
[project.entry-points."protean.databases"]
delegating_memory = "delegating_provider:register"
```

Then follow the shared steps in [Register an adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/#register-an-adapter).

The PostgreSQL provider needs the `postgresql` extra, which installs SQLAlchemy, Alembic and psycopg. It registers in its own module, which imports SQLAlchemy at the top. When SQLAlchemy is not installed, loading the entry point raises `ImportError`, and Protean skips that entry point. A domain that names the provider then fails as for any unknown name. When SQLAlchemy is installed and no PostgreSQL driver is, the provider registers, and `domain.init()` raises `ConfigurationError` that names the extra to install.

## Run the conformance suite

The suite is in `tests/conformance/database/`. Run it from a source checkout, as [Run the conformance suite](https://docs.proteanhq.com/dev/guides/write-an-adapter/#run-the-conformance-suite) describes:

```
protean test test-adapter --port database --provider <name>
```

The suite deletes every record after each test, so point it only at a test database.

This command runs the suite against the example:

```
PYTHONPATH=docs_src/guides/write-an-adapter/database \
    python -m pytest tests/conformance/database -p delegating_provider \
    --port database --adapter delegating_memory
```

## Configure it in `domain.toml`

A domain selects the adapter by its registered name in a `[databases.<name>]` table. Every domain has a `default` database:

```
[databases.default]
provider = "delegating_memory"
```

Protean passes the whole table, `provider` included, to the adapter's constructor as `config`. The adapter reads its own settings from it, such as the `database_uri` the PostgreSQL provider reads. [Configuration](https://docs.proteanhq.com/dev/reference/adapters/database/#configuration) lists the options of the built-in providers.
