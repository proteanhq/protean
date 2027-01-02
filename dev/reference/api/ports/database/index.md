# DatabasePort

The database Ports are the contract a database adapter implements. Every database adapter implements `DatabasePort`. Two sub-protocols add members for a capability flag:

- `RawQueryDatabasePort` adds `raw()`. An adapter that declares `DatabaseCapabilities.RAW_QUERIES` implements it.
- `SchemaMigrationDatabasePort` adds `metadata` and `schema_migrator()`. An adapter that declares `DatabaseCapabilities.SCHEMA_MIGRATIONS` implements it.

Protean wraps each adapter in the `Database` service, and `domain.databases[name]` returns the service. The service refuses an adapter that declares one of the two flags without subclassing its sub-protocol.

See [Database Adapters](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) for concrete adapter configuration, and [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md) to write one.

Bases: `Protocol`

The members every database provider implements.

A provider holds one database's connection settings. It returns sessions and DAOs, builds the database model for each entity, and creates and drops the tables or indices the domain's elements need. An adapter subclasses this protocol explicitly, or the sub-protocol of each capability flag it declares: `RawQueryDatabasePort` or `SchemaMigrationDatabasePort`.

Source code in `src/protean/port/database.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## database_type

```
database_type: str
```

A short identifier for the database, such as `"memory"`, `"elasticsearch"` or one of the SQLAlchemy dialect names.

## database_model_class

```
database_model_class: type[DatabaseModel]
```

The base class of the provider's database models. It reads the rename form of a declared database model with no connection.

## capabilities

```
capabilities: DatabaseCapabilities
```

The behaviours this provider supports.

## get_session

```
get_session() -> SessionProtocol
```

Return the session a Unit of Work commits or rolls back.

The session's transaction is open and ready to use. For a backend without transactions, the session's methods do nothing and its `is_active` is `True`.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def get_session(self) -> SessionProtocol:
    """Return the session a Unit of Work commits or rolls back.

    The session's transaction is open and ready to use. For a backend without
    transactions, the session's methods do nothing and its `is_active` is
    `True`.
    """
```

## new_session

```
new_session() -> SessionProtocol
```

Return a new session, independent of any session a Unit of Work holds.

The `DAO` service runs a standalone operation in it, and ends it with `commit` or `rollback` and then `close`.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def new_session(self) -> SessionProtocol:
    """Return a new session, independent of any session a Unit of Work holds.

    The `DAO` service runs a standalone operation in it, and ends it with
    `commit` or `rollback` and then `close`.
    """
```

## commit

```
commit(session: SessionProtocol) -> None
```

Commit `session`.

| RAISES                 | DESCRIPTION                                                          |
| ---------------------- | -------------------------------------------------------------------- |
| `ExpectedVersionError` | A version-checked write in the session found a newer stored version. |

Source code in `src/protean/port/database.py`

```
@abstractmethod
def commit(self, session: SessionProtocol) -> None:
    """Commit `session`.

    Raises:
        ExpectedVersionError: A version-checked write in the session found
            a newer stored version.
    """
```

## rollback

```
rollback(session: SessionProtocol) -> None
```

Roll back `session`.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def rollback(self, session: SessionProtocol) -> None:
    """Roll back `session`."""
```

## flush

```
flush(session: SessionProtocol) -> None
```

Run `session`'s pending writes inside its transaction, without committing.

Does nothing by default, for a session that writes at commit.

| RAISES                 | DESCRIPTION                                                          |
| ---------------------- | -------------------------------------------------------------------- |
| `ExpectedVersionError` | A version-checked write in the session found a newer stored version. |

Source code in `src/protean/port/database.py`

```
def flush(self, session: SessionProtocol) -> None:
    """Run `session`'s pending writes inside its transaction, without committing.

    Does nothing by default, for a session that writes at commit.

    Raises:
        ExpectedVersionError: A version-checked write in the session found
            a newer stored version.
    """
    # Mypy treats a Protocol member with a docstring-only body as abstract.
    # Without this return, every provider would have to implement `flush`.
    return None  # noqa: RET501
```

## flush_early

```
flush_early(session: SessionProtocol) -> None
```

Run `session`'s pending writes for `DAO.flush()`, without committing.

A save that writes an aggregate with child entities calls `DAO.flush()`. Calls `flush` by default.

Override it when the adapter's `flush` holds a lock of the adapter's own until the session commits. The override flushes and takes no hold that lasts past its return. Without the override, two Units of Work that flush two databases early, in opposite orders, can deadlock. An adapter that wraps another adapter forwards both members.

| RAISES                 | DESCRIPTION                                                          |
| ---------------------- | -------------------------------------------------------------------- |
| `ExpectedVersionError` | A version-checked write in the session found a newer stored version. |

Source code in `src/protean/port/database.py`

```
def flush_early(self, session: SessionProtocol) -> None:
    """Run `session`'s pending writes for `DAO.flush()`, without committing.

    A save that writes an aggregate with child entities calls `DAO.flush()`.
    Calls `flush` by default.

    Override it when the adapter's `flush` holds a lock of the adapter's own
    until the session commits. The override flushes and takes no hold that
    lasts past its return. Without the override, two Units of Work that
    flush two databases early, in opposite orders, can deadlock. An adapter
    that wraps another adapter forwards both members.

    Raises:
        ExpectedVersionError: A version-checked write in the session found
            a newer stored version.
    """
    self.flush(session)
```

## get_connection

```
get_connection() -> object
```

Return the adapter's native handle.

For example, a SQLAlchemy session or an Elasticsearch client.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def get_connection(self) -> object:
    """Return the adapter's native handle.

    For example, a SQLAlchemy session or an Elasticsearch client.
    """
```

## ping

```
ping() -> bool
```

Return whether the database is reachable.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def ping(self) -> bool:
    """Return whether the database is reachable."""
```

## health

```
health() -> DatabaseHealth
```

Return the provider's health record.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def health(self) -> DatabaseHealth:
    """Return the provider's health record."""
```

## close

```
close() -> None
```

Release the provider's connections and pools. Does nothing by default.

Source code in `src/protean/port/database.py`

```
def close(self) -> None:
    """Release the provider's connections and pools. Does nothing by default."""
    # Mypy treats a Protocol member with a docstring-only body as abstract.
    # Without this return, every provider would have to implement `close`.
    return None  # noqa: RET501
```

## clear

```
clear() -> None
```

Remove every record from the provider's store.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def clear(self) -> None:
    """Remove every record from the provider's store."""
```

## create_schema

```
create_schema() -> None
```

Create the missing tables or indices that the domain's elements need.

Does nothing by default.

Source code in `src/protean/port/database.py`

```
def create_schema(self) -> None:
    """Create the missing tables or indices that the domain's elements need.

    Does nothing by default.
    """
    # Mypy treats a Protocol member with a docstring-only body as abstract.
    # Without this return, every provider would have to implement
    # `create_schema`.
    return None  # noqa: RET501
```

## drop_schema

```
drop_schema() -> None
```

Drop the tables or indices the domain's elements own.

Does nothing by default.

Source code in `src/protean/port/database.py`

```
def drop_schema(self) -> None:
    """Drop the tables or indices the domain's elements own.

    Does nothing by default.
    """
    # Mypy treats a Protocol member with a docstring-only body as abstract.
    # Without this return, every provider would have to implement
    # `drop_schema`.
    return None  # noqa: RET501
```

## dao_for

```
dao_for(entity_cls: type[Entity | Projection], model_cls: type[DatabaseModelPort]) -> DAOPort
```

Return the adapter DAO that stores `entity_cls` through `model_cls`.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def dao_for(
    self,
    entity_cls: "type[Entity | Projection]",
    model_cls: "type[DatabaseModelPort]",
) -> "DAOPort":
    """Return the adapter DAO that stores `entity_cls` through `model_cls`."""
```

## model_for

```
model_for(entity_cls: type[Entity | Projection], model_cls: type[DatabaseModel] | None = None) -> type[DatabaseModelPort]
```

Return the database model class for `entity_cls`.

When `model_cls` is a user-defined model, it returns a subclass of that model with the adapter's internals added. It returns `model_cls` unchanged when `model_cls` already subclasses the adapter's model class. Without `model_cls`, it builds a model from the entity's fields. The adapter caches each class it builds or decorates per entity, and later calls for that entity return the cached class.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def model_for(
    self,
    entity_cls: "type[Entity | Projection]",
    model_cls: "type[DatabaseModel] | None" = None,
) -> "type[DatabaseModelPort]":
    """Return the database model class for `entity_cls`.

    When `model_cls` is a user-defined model, it returns a subclass of that
    model with the adapter's internals added. It returns `model_cls`
    unchanged when `model_cls` already subclasses the adapter's model class.
    Without `model_cls`, it builds a model from the entity's fields. The
    adapter caches each class it builds or decorates per entity, and later
    calls for that entity return the cached class.
    """
```

## get_lookups

```
get_lookups() -> Mapping[str, type[LookupPort]]
```

Return the provider class's lookup classes, keyed by lookup name.

Source code in `src/protean/port/database.py`

```
@classmethod
@abstractmethod
def get_lookups(cls) -> "Mapping[str, type[LookupPort]]":
    """Return the provider class's lookup classes, keyed by lookup name."""
```

## get_lookup

```
get_lookup(lookup_name: str) -> type[LookupPort]
```

Return the lookup class registered under `lookup_name`.

| RAISES                | DESCRIPTION                                                                               |
| --------------------- | ----------------------------------------------------------------------------------------- |
| `NotImplementedError` | No lookup is registered under lookup_name. The message names the lookup and the provider. |

Source code in `src/protean/port/database.py`

```
@abstractmethod
def get_lookup(self, lookup_name: str) -> "type[LookupPort]":
    """Return the lookup class registered under `lookup_name`.

    Raises:
        NotImplementedError: No lookup is registered under `lookup_name`.
            The message names the lookup and the provider.
    """
```

## RawQueryDatabasePort

Bases: `DatabasePort`, `Protocol`

The protocol of a provider that runs raw queries.

A provider that declares `DatabaseCapabilities.RAW_QUERIES` subclasses this protocol and implements `raw`.

Source code in `src/protean/port/database.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## raw

```
raw(query: Any, data: Any = None) -> Any
```

Run `query` on the provider's connection and return the result unchanged.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def raw(self, query: Any, data: Any = None) -> Any:
    """Run `query` on the provider's connection and return the result unchanged."""
```

## SchemaMigrationDatabasePort

Bases: `DatabasePort`, `Protocol`

The protocol of a provider that keeps a versioned schema history.

A provider that declares `DatabaseCapabilities.SCHEMA_MIGRATIONS` subclasses this protocol and implements its members.

Source code in `src/protean/port/database.py`

```
def __init__(
    self, name: str, domain: "Domain", config: Mapping[str, Any]
) -> None: ...
```

## metadata

```
metadata: MetaData
```

The SQLAlchemy `MetaData` holding every table the provider owns.

## schema_migrator

```
schema_migrator(directory: Path) -> SchemaMigrator
```

Return the schema migrator that keeps its history in `directory`.

Source code in `src/protean/port/database.py`

```
@abstractmethod
def schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
    """Return the schema migrator that keeps its history in `directory`."""
```

## DatabaseCapabilities

Bases: `Flag`

The behaviours a database provider supports.

Each provider declares one value through `DatabasePort.capabilities`. The value is most often a named set, such as `RELATIONAL`. The flags are independent, so a provider can declare any combination of them.

## CRUD

```
CRUD = auto()
```

Writes, reads and deletes of single records.

## FILTER

```
FILTER = auto()
```

Queries that filter records by lookup criteria.

## BULK_OPERATIONS

```
BULK_OPERATIONS = auto()
```

`update_all` and `delete_all`.

## ORDERING

```
ORDERING = auto()
```

Sorting in the store, such as SQL `ORDER BY`.

## TRANSACTIONS

```
TRANSACTIONS = auto()
```

Atomic commit and rollback in the store.

## SIMULATED_TRANSACTIONS

```
SIMULATED_TRANSACTIONS = auto()
```

Commit and rollback inside the process, with no durability.

## OPTIMISTIC_LOCKING

```
OPTIMISTIC_LOCKING = auto()
```

Version-checked writes, as `DAOPort.update` describes them.

## RAW_QUERIES

```
RAW_QUERIES = auto()
```

Queries in the store's native language, through `RawQueryDatabasePort`.

## SCHEMA_MANAGEMENT

```
SCHEMA_MANAGEMENT = auto()
```

Creating and dropping the tables or indices of the domain's elements.

## CONNECTION_POOLING

```
CONNECTION_POOLING = auto()
```

A pool of reused connections.

## SCHEMA_MIGRATIONS

```
SCHEMA_MIGRATIONS = auto()
```

Versioned schema changes through a `SchemaMigrator`.

## NATIVE_JSON

```
NATIVE_JSON = auto()
```

JSON columns in the store.

## NATIVE_ARRAY

```
NATIVE_ARRAY = auto()
```

Array columns in the store.

## NATIVE_CLAIM

```
NATIVE_CLAIM = auto()
```

Claims of rows in one statement, through `NativeClaimPort`.

## BOUNDED_DELETE

```
BOUNDED_DELETE = auto()
```

Deletes of up to `limit` rows in one operation, with no separate read of their ids.

## FILTERED_CLAIM_CANDIDATES

```
FILTERED_CLAIM_CANDIDATES = auto()
```

Claim candidate pages that leave held rows out.

## INSERT_IF_ABSENT

```
INSERT_IF_ABSENT = auto()
```

Writes of a row only when no other row holds its unique key, in one atomic step.

## BASIC_STORAGE

```
BASIC_STORAGE = CRUD | FILTER | BULK_OPERATIONS | ORDERING
```

The set every provider supports.

## DatabaseHealth

What `DatabasePort.health` reports.

## pool

```
pool: PoolStats | None
```

The provider's connection pool, or `None` for a provider without one or whose pool keeps no counters.

## SessionProtocol

Bases: `Protocol`

The session that `DatabasePort.get_session` and `new_session` return.

The adapter of a store without transactions, such as Elasticsearch, makes each session method a no-op. Its session's constructor sets `is_active` to `True`.

## is_active

```
is_active: bool
```

Whether the session can run operations without a rollback first.

## commit

```
commit() -> None
```

Commit the session's transaction.

Source code in `src/protean/port/database.py`

```
def commit(self) -> None:
    """Commit the session's transaction."""
    ...
```

## rollback

```
rollback() -> None
```

Roll back the session's transaction.

Source code in `src/protean/port/database.py`

```
def rollback(self) -> None:
    """Roll back the session's transaction."""
    ...
```

## close

```
close() -> None
```

End the session and release its resources.

Source code in `src/protean/port/database.py`

```
def close(self) -> None:
    """End the session and release its resources."""
    ...
```

## SchemaMigrator

Bases: `Protocol`

The migrator that `Database.schema_migrator` returns.

A schema migrator keeps a versioned history of one provider's schema in a folder on disk. The `protean db` migration commands call the migrator. The commands never import the migration tool that the migrator wraps.

## init

```
init(domain_path: str) -> None
```

Create the migrations folder for `domain_path`.

| RAISES               | DESCRIPTION                                                     |
| -------------------- | --------------------------------------------------------------- |
| `ConfigurationError` | The folder exists and is not empty. The folder stays unchanged. |

Source code in `src/protean/port/database.py`

```
def init(self, domain_path: str) -> None:
    """Create the migrations folder for ``domain_path``.

    Raises:
        ConfigurationError: The folder exists and is not empty. The folder
            stays unchanged.
    """
```

## migrate

```
migrate(message: str) -> Path | None
```

Write a migration from the change between the model and the database.

| RETURNS | DESCRIPTION |
| ------- | ----------- |
| \`Path  | None\`      |
| \`Path  | None\`      |

| RAISES               | DESCRIPTION                          |
| -------------------- | ------------------------------------ |
| `ConfigurationError` | The migration tool reports an error. |

Source code in `src/protean/port/database.py`

```
def migrate(self, message: str) -> pathlib.Path | None:
    """Write a migration from the change between the model and the database.

    Returns:
        The path of the written migration file, or ``None`` when the model
        and the database do not differ. No file is written in that case.

    Raises:
        ConfigurationError: The migration tool reports an error.
    """
```

## upgrade

```
upgrade(revision: str = 'head', sql: bool = False) -> None
```

Apply migrations up to `revision`.

With `sql`, print the SQL instead and do not connect to the database.

| RAISES               | DESCRIPTION                          |
| -------------------- | ------------------------------------ |
| `ConfigurationError` | The migration tool reports an error. |

Source code in `src/protean/port/database.py`

```
def upgrade(self, revision: str = "head", sql: bool = False) -> None:
    """Apply migrations up to ``revision``.

    With ``sql``, print the SQL instead and do not connect to the database.

    Raises:
        ConfigurationError: The migration tool reports an error.
    """
```

## downgrade

```
downgrade(revision: str, sql: bool = False) -> None
```

Revert migrations down to `revision`.

With `sql`, print the SQL instead and do not connect to the database.

| RAISES               | DESCRIPTION                          |
| -------------------- | ------------------------------------ |
| `ConfigurationError` | The migration tool reports an error. |

Source code in `src/protean/port/database.py`

```
def downgrade(self, revision: str, sql: bool = False) -> None:
    """Revert migrations down to ``revision``.

    With ``sql``, print the SQL instead and do not connect to the database.

    Raises:
        ConfigurationError: The migration tool reports an error.
    """
```

## check

```
check() -> list[str]
```

Compare the database with the provider's table definitions.

Writes nothing to the database.

| RETURNS     | DESCRIPTION                                                       |
| ----------- | ----------------------------------------------------------------- |
| `list[str]` | A list with one line per difference, such as                      |
| `list[str]` | add_column order.discount. Each line has the form                 |
| `list[str]` | <operation> <table>\[.<column or index>\]. The list is empty when |
| `list[str]` | the database and the table definitions agree.                     |

| RAISES               | DESCRIPTION                                                                                          |
| -------------------- | ---------------------------------------------------------------------------------------------------- |
| `ConfigurationError` | The database is not at the latest migration, cannot be read, or the migration tool reports an error. |

Source code in `src/protean/port/database.py`

```
def check(self) -> list[str]:
    """Compare the database with the provider's table definitions.

    Writes nothing to the database.

    Returns:
        A list with one line per difference, such as
        ``add_column order.discount``. Each line has the form
        ``<operation> <table>[.<column or index>]``. The list is empty when
        the database and the table definitions agree.

    Raises:
        ConfigurationError: The database is not at the latest migration,
            cannot be read, or the migration tool reports an error.
    """
```

## PoolStats

Bases: `TypedDict`

The state of an adapter's connection pool.

`CacheHealth`, `DatabaseHealth` and `EventStoreHealth` carry one in `pool`, or `None` for an adapter without a pool.

## size

```
size: int
```

Connections the pool holds open, idle or in use.

## checked_out

```
checked_out: int
```

Connections a caller is using now.

## overflow

```
overflow: int
```

Connections opened past `size`, up to the pool's overflow limit.

## checked_in

```
checked_in: int
```

Idle connections waiting in the pool.

## Database

Service that stores a domain's elements in one database adapter.

`domain.databases[<name>]` returns one. The adapter stays internal, so application code reads the database's settings through `config` and the native handle through `get_connection()`.

| RAISES               | DESCRIPTION                                                                                                                                      |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `ConfigurationError` | The adapter declares RAW_QUERIES without subclassing RawQueryDatabasePort, or SCHEMA_MIGRATIONS without subclassing SchemaMigrationDatabasePort. |

Source code in `src/protean/infra/database.py`

```
def __init__(self, domain: "Domain", name: str, adapter: DatabasePort) -> None:
    self.domain = domain
    self.name = name
    self._adapter = adapter
    self._check_capability_ports()
    # Whether the framework creates, clears and drops the database's tables.
    self._managed: bool = adapter.config.get("managed", True)
```

## config

```
config: Mapping[str, Any]
```

The database's settings from the domain config.

## capabilities

```
capabilities: DatabaseCapabilities
```

The behaviours the adapter supports.

## metadata

```
metadata: MetaData
```

The SQLAlchemy `MetaData` holding every table this database owns.

| RAISES              | DESCRIPTION                                     |
| ------------------- | ----------------------------------------------- |
| `NotSupportedError` | The adapter does not declare SCHEMA_MIGRATIONS. |

## raw

```
raw(query: Any, data: Any = None) -> Any
```

Run `query` in the store's native language and return the result unchanged.

| RAISES              | DESCRIPTION                               |
| ------------------- | ----------------------------------------- |
| `NotSupportedError` | The adapter does not declare RAW_QUERIES. |

Source code in `src/protean/infra/database.py`

```
def raw(self, query: Any, data: Any = None) -> Any:
    """Run ``query`` in the store's native language and return the result unchanged.

    Raises:
        NotSupportedError: The adapter does not declare ``RAW_QUERIES``.
    """
    self._require(DatabaseCapabilities.RAW_QUERIES, "raw queries")
    return cast(RawQueryDatabasePort, self._adapter).raw(query, data)
```

## ping

```
ping() -> bool
```

Return whether the database is reachable.

Source code in `src/protean/infra/database.py`

```
def ping(self) -> bool:
    """Return whether the database is reachable."""
    return self._adapter.ping()
```

## health

```
health() -> DatabaseHealth
```

Return the database's health record.

Source code in `src/protean/infra/database.py`

```
def health(self) -> DatabaseHealth:
    """Return the database's health record."""
    return self._adapter.health()
```

## get_connection

```
get_connection() -> object
```

Return the adapter's native handle, such as a SQLAlchemy session.

Source code in `src/protean/infra/database.py`

```
def get_connection(self) -> object:
    """Return the adapter's native handle, such as a SQLAlchemy session."""
    return self._adapter.get_connection()
```

## clear

```
clear() -> None
```

Remove every record of the domain's elements from the database.

A SQL database keeps the rows of a SQL event store that shares it.

Source code in `src/protean/infra/database.py`

```
def clear(self) -> None:
    """Remove every record of the domain's elements from the database.

    A SQL database keeps the rows of a SQL event store that shares it.
    """
    self._adapter.clear()
```

## schema_migrator

```
schema_migrator(directory: Path) -> SchemaMigrator
```

Return the schema migrator that keeps its history in `directory`.

| RAISES              | DESCRIPTION                                     |
| ------------------- | ----------------------------------------------- |
| `NotSupportedError` | The adapter does not declare SCHEMA_MIGRATIONS. |

Source code in `src/protean/infra/database.py`

```
def schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
    """Return the schema migrator that keeps its history in ``directory``.

    Raises:
        NotSupportedError: The adapter does not declare ``SCHEMA_MIGRATIONS``.
    """
    self._require(DatabaseCapabilities.SCHEMA_MIGRATIONS, "schema migrations")
    return cast(SchemaMigrationDatabasePort, self._adapter).schema_migrator(
        directory
    )
```

## DatabaseModelPort

Bases: `Protocol`

The class methods the framework calls on an adapter's database model.

A DAO converts an entity to a record with `from_entity` on each single-entity write, and a query converts records back with `to_entity` or `to_records`. Protean calls each member on the model class.

`DatabaseModel`, the base of each custom model, satisfies this Protocol structurally.

## from_entity

```
from_entity(entity: Entity | Projection) -> Any
```

Return the storage record for `entity`, ready for the adapter to persist.

Source code in `src/protean/port/database.py`

```
@classmethod
@abstractmethod
def from_entity(cls, entity: "Entity | Projection") -> Any:
    """Return the storage record for `entity`, ready for the adapter to persist."""
```

## to_entity

```
to_entity(item: Any) -> Entity | Projection
```

Build the entity, aggregate or projection in the storage record `item`.

Source code in `src/protean/port/database.py`

```
@classmethod
@abstractmethod
def to_entity(cls, item: Any) -> "Entity | Projection":
    """Build the entity, aggregate or projection in the storage record `item`."""
```

## to_records

```
to_records(items: list[Any], fields: list[str]) -> list[Record]
```

Return one read-only `Record` per storage record in `items`, in order.

Each `Record` holds only the attributes `fields` names, keyed by these domain names, such as `status` or `ship__city`.

Source code in `src/protean/port/database.py`

```
@classmethod
@abstractmethod
def to_records(cls, items: list[Any], fields: list[str]) -> "list[Record]":
    """Return one read-only `Record` per storage record in `items`, in order.

    Each `Record` holds only the attributes `fields` names, keyed by these
    domain names, such as `status` or `ship__city`.
    """
```

## stored_names

```
stored_names() -> dict[str, str]
```

Return the stored name of each attribute the model stores, keyed by domain name.

A field is keyed by its name, a link to a parent by `<field>_<linked attribute>`, such as `order_id`, and a value object's attribute by `<field>__<attribute>`. A link keeps that key when `via` on the parent's field names it otherwise. The link of a parent's annotated field with no `via` is keyed `<parent>_id`, whatever the parent's identifier is called. When a child holds more than one link to a parent, each is keyed by its own name. A `via` link that Protean adds to the child is keyed by its own name when the child has another field, or stores another attribute, under the default name. A `via` link that the child declares as a field is keyed by that field's name. `_version` has no entry.

Source code in `src/protean/port/database.py`

```
@classmethod
@abstractmethod
def stored_names(cls) -> dict[str, str]:
    """Return the stored name of each attribute the model stores, keyed by domain name.

    A field is keyed by its name, a link to a parent by
    `<field>_<linked attribute>`, such as `order_id`, and a value object's
    attribute by `<field>__<attribute>`. A link keeps that key when `via` on
    the parent's field names it otherwise. The link of a parent's annotated
    field with no `via` is keyed `<parent>_id`, whatever the parent's
    identifier is called. When a child holds more than one link to a
    parent, each is keyed by its own name. A `via` link that Protean adds to the child
    is keyed by its own name when the child has another field, or stores
    another attribute, under the default name. A `via` link that the child
    declares as a field is keyed by that field's name. `_version` has no
    entry.
    """
```

## DAOPort

An adapter's DAO class implements `DAOPort`, and subclasses the optional DAO ports whose flags its database declares.

Bases: `Protocol`

The storage operations every database adapter's DAO implements.

Every name an operation receives is a stored name: the keys and `F` targets of `criteria`, `order_by`, `fields`, the keys of values to write and the names in a `HoldBack`. :class:`protean.infra.dao.DAO` translates domain names before each call. A filter key whose stored name holds `__` always ends in `__<lookup>`.

A DAO reads and writes the rows of one entity class in one database, as database model objects. An adapter's DAO class subclasses this protocol explicitly.

Each operation that touches stored rows takes its session as the first argument. The DAO runs the operation in that session and leaves the session open and uncommitted. It never picks a session of its own. The DAO of a store with no transactions, such as Elasticsearch, ignores the session and writes each change immediately. The `DAO` service in `protean.infra.dao` supplies the session, ends a standalone transaction and builds the entity-level operations from the DAO's operations.

The adapter DAO class sets the four attributes in its own constructor. The protocol supplies no constructor body.

Source code in `src/protean/port/dao.py`

```
def __init__(
    self,
    provider: Any,
    entity_cls: type[Entity],
    database_model_cls: type[DatabaseModelPort],
) -> None: ...
```

## schema_name

```
schema_name: str
```

The table, index or store key the entity's rows live under.

## filter

```
filter(session: SessionProtocol, criteria: Q, *, offset: int = 0, limit: int = 10, order_by: Sequence[str] = (), with_total: bool = True, fields: Sequence[str] | None = None) -> ResultSet
```

Return one page of the rows that match `criteria`.

| PARAMETER    | DESCRIPTION                                                                                                                                                                                                                           |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `session`    | The session to read in. **TYPE:** `SessionProtocol`                                                                                                                                                                                   |
| `criteria`   | The filter conditions. **TYPE:** `Q`                                                                                                                                                                                                  |
| `offset`     | The number of matching rows to skip. **TYPE:** `int` **DEFAULT:** `0`                                                                                                                                                                 |
| `limit`      | The most rows to return. **TYPE:** `int` **DEFAULT:** `10`                                                                                                                                                                            |
| `order_by`   | Keys to sort by, applied in turn. A - prefix sorts that key descending. **TYPE:** `Sequence[str]` **DEFAULT:** `()`                                                                                                                   |
| `with_total` | When False, the caller does not need the full match count. The adapter may skip computing it (for example, SQL's separate COUNT query) and set ResultSet.total to the size of the returned page. **TYPE:** `bool` **DEFAULT:** `True` |
| `fields`     | Stored names to fetch, set by QuerySet.only(). The identifier is always among them. The adapter fetches only those columns. None fetches full rows. **TYPE:** \`Sequence[str]                                                         |

| RETURNS     | DESCRIPTION                                      |
| ----------- | ------------------------------------------------ |
| `ResultSet` | A ResultSet whose items are raw storage records. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def filter(
    self,
    session: SessionProtocol,
    criteria: Q,
    *,
    offset: int = 0,
    limit: int = 10,
    order_by: Sequence[str] = (),
    with_total: bool = True,
    fields: Sequence[str] | None = None,
) -> ResultSet:
    """Return one page of the rows that match ``criteria``.

    Args:
        session: The session to read in.
        criteria: The filter conditions.
        offset: The number of matching rows to skip.
        limit: The most rows to return.
        order_by: Keys to sort by, applied in turn. A ``-`` prefix sorts
            that key descending.
        with_total: When ``False``, the caller does not need the full
            match count. The adapter may skip computing it (for example,
            SQL's separate ``COUNT`` query) and set ``ResultSet.total`` to
            the size of the returned page.
        fields: Stored names to fetch, set by ``QuerySet.only()``. The
            identifier is always among them. The adapter fetches only those
            columns. ``None`` fetches full rows.

    Returns:
        A ``ResultSet`` whose ``items`` are raw storage records.
    """
```

## count

```
count(session: SessionProtocol, criteria: Q) -> int
```

Count the rows that match `criteria` without fetching them.

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def count(self, session: SessionProtocol, criteria: Q) -> int:
    """Count the rows that match ``criteria`` without fetching them."""
```

## insert

```
insert(session: SessionProtocol, model: Any) -> Any
```

Write `model` as a new row and return the model object.

| RAISES            | DESCRIPTION                                                                            |
| ----------------- | -------------------------------------------------------------------------------------- |
| `ValidationError` | A unique field's value is already stored, on a store that checks unique fields itself. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def insert(self, session: SessionProtocol, model: Any) -> Any:
    """Write ``model`` as a new row and return the model object.

    Raises:
        ValidationError: A unique field's value is already stored, on a
            store that checks unique fields itself.
    """
```

## update

```
update(session: SessionProtocol, model: Any, *, expected_version: int | None = None) -> Any
```

Write `model` over its stored row and return the model object.

When `expected_version` is not `None`, the adapter rejects the write when the stored version differs, including when another writer commits a new version between the check and the write. For example, the SQL adapter compares the version it loads, and the mapper's version column makes a late `UPDATE` fail at flush or commit.

| RAISES                 | DESCRIPTION                                    |
| ---------------------- | ---------------------------------------------- |
| `ObjectNotFoundError`  | No row is stored under the model's identifier. |
| `ExpectedVersionError` | The stored version is not expected_version.    |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def update(
    self,
    session: SessionProtocol,
    model: Any,
    *,
    expected_version: int | None = None,
) -> Any:
    """Write ``model`` over its stored row and return the model object.

    When ``expected_version`` is not ``None``, the adapter rejects the
    write when the stored version differs, including when another writer
    commits a new version between the check and the write. For example,
    the SQL adapter compares the version it loads, and the mapper's
    version column makes a late ``UPDATE`` fail at flush or commit.

    Raises:
        ObjectNotFoundError: No row is stored under the model's identifier.
        ExpectedVersionError: The stored version is not
            ``expected_version``.
    """
```

## update_all

```
update_all(session: SessionProtocol, criteria: Q, values: Mapping[str, Any]) -> int
```

Write `values` to every row that matches `criteria`.

| RETURNS | DESCRIPTION                                              |
| ------- | -------------------------------------------------------- |
| `int`   | The number of rows that matched criteria. An adapter may |
| `int`   | return 0 without reading the store when values is empty, |
| `int`   | as the Elasticsearch adapter does.                       |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def update_all(
    self, session: SessionProtocol, criteria: Q, values: Mapping[str, Any]
) -> int:
    """Write ``values`` to every row that matches ``criteria``.

    Returns:
        The number of rows that matched ``criteria``. An adapter may
        return ``0`` without reading the store when ``values`` is empty,
        as the Elasticsearch adapter does.
    """
```

## delete

```
delete(session: SessionProtocol, model: Any) -> Any
```

Delete the row under `model`'s identifier and return the model object.

| RAISES                | DESCRIPTION                            |
| --------------------- | -------------------------------------- |
| `ObjectNotFoundError` | No row is stored under the identifier. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def delete(self, session: SessionProtocol, model: Any) -> Any:
    """Delete the row under ``model``'s identifier and return the model object.

    Raises:
        ObjectNotFoundError: No row is stored under the identifier.
    """
```

## delete_all

```
delete_all(session: SessionProtocol, criteria: Q | None = None) -> int
```

Delete every row that matches `criteria`.

| PARAMETER  | DESCRIPTION                                                                        |
| ---------- | ---------------------------------------------------------------------------------- |
| `session`  | The session to delete in. **TYPE:** `SessionProtocol`                              |
| `criteria` | The filter conditions. None deletes every row of the table or index. **TYPE:** \`Q |

| RETURNS | DESCRIPTION                               |
| ------- | ----------------------------------------- |
| `int`   | The number of rows that matched criteria. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def delete_all(self, session: SessionProtocol, criteria: Q | None = None) -> int:
    """Delete every row that matches ``criteria``.

    Args:
        session: The session to delete in.
        criteria: The filter conditions. ``None`` deletes every row of the
            table or index.

    Returns:
        The number of rows that matched ``criteria``.
    """
```

## has_table

```
has_table() -> bool
```

Return whether the table, index or collection exists in the store.

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def has_table(self) -> bool:
    """Return whether the table, index or collection exists in the store."""
```

## claim_lock

```
claim_lock() -> AbstractContextManager[object]
```

Return the lock the portable claim and bounded delete hold while they run.

`DAO.update_all` holds it as well. The default returns `contextlib.nullcontext()`, which locks nothing. An adapter whose store has no row locks overrides this method with a real lock.

Source code in `src/protean/port/dao.py`

```
def claim_lock(self) -> AbstractContextManager[object]:
    """Return the lock the portable claim and bounded delete hold while they run.

    ``DAO.update_all`` holds it as well. The default returns
    ``contextlib.nullcontext()``, which locks nothing. An adapter whose
    store has no row locks overrides this method with a real lock.
    """
    return nullcontext()
```

## RawQueryDAOPort

Bases: `Protocol`

A DAO that runs a raw query.

A DAO class subclasses this port when it implements :meth:`raw`. The provider declares `DatabaseCapabilities.RAW_QUERIES`.

## raw

```
raw(session: SessionProtocol, query: Any, data: Any = None) -> ResultSet
```

Run a raw query on the database and return the matching records.

`QuerySet.raw()` calls this through the `DAO` service. The query bypasses the Unit of Work. Raise an exception when a result cannot be turned into a record.

| PARAMETER | DESCRIPTION                                                                                                     |
| --------- | --------------------------------------------------------------------------------------------------------------- |
| `session` | The session the service supplies. **TYPE:** `SessionProtocol`                                                   |
| `query`   | The query, passed to the database as it is. **TYPE:** `Any`                                                     |
| `data`    | A mapping of the values to bind to the query's named placeholders, or None. **TYPE:** `Any` **DEFAULT:** `None` |

| RETURNS     | DESCRIPTION                                            |
| ----------- | ------------------------------------------------------ |
| `ResultSet` | A ResultSet of the storage records the query returned. |

| RAISES                | DESCRIPTION                                         |
| --------------------- | --------------------------------------------------- |
| `IncorrectUsageError` | data is neither None nor a mapping.                 |
| `NotSupportedError`   | The adapter cannot bind data and data is not empty. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def raw(self, session: SessionProtocol, query: Any, data: Any = None) -> ResultSet:
    """Run a raw query on the database and return the matching records.

    ``QuerySet.raw()`` calls this through the ``DAO`` service. The query
    bypasses the Unit of Work. Raise an exception when a result cannot be
    turned into a record.

    Args:
        session: The session the service supplies.
        query: The query, passed to the database as it is.
        data: A mapping of the values to bind to the query's named
            placeholders, or ``None``.

    Returns:
        A ``ResultSet`` of the storage records the query returned.

    Raises:
        IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
        NotSupportedError: The adapter cannot bind ``data`` and ``data`` is
            not empty.
    """
```

## InsertIfAbsentPort

Bases: `Protocol`

A DAO that writes a row only when no other row holds its unique key.

A DAO class subclasses this port when it implements both abstract members. The provider declares `DatabaseCapabilities.INSERT_IF_ABSENT`, and `DAO.save_if_absent` then writes through these members instead of checking the key and saving in two steps. A DAO class that also overrides `_insert_all_in_savepoint` lets a Unit of Work commit write its outbox rows in one savepoint. The default returns `None`, and the commit then writes the rows one at a time.

The unique key is the values of the fields of each `Index` the entity declares with `unique=True` and no `where` predicate. Each member makes the check and the write one atomic step.

## insert_if_absent

```
insert_if_absent(session: SessionProtocol, model: Any) -> bool
```

Write `model` as a new row unless another row holds one of its unique keys.

| RETURNS | DESCRIPTION                                                 |
| ------- | ----------------------------------------------------------- |
| `bool`  | True when the row was written, False when another row holds |
| `bool`  | a key.                                                      |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def insert_if_absent(self, session: SessionProtocol, model: Any) -> bool:
    """Write ``model`` as a new row unless another row holds one of its unique keys.

    Returns:
        ``True`` when the row was written, ``False`` when another row holds
        a key.
    """
```

## update_if_absent

```
update_if_absent(session: SessionProtocol, model: Any, *, expected_version: int | None = None) -> bool
```

Overwrite `model`'s row unless another row holds one of its unique keys.

Checks `expected_version` as :meth:`DAOPort.update` does.

| RETURNS | DESCRIPTION                                                 |
| ------- | ----------------------------------------------------------- |
| `bool`  | True when the row was written, False when another row holds |
| `bool`  | a key.                                                      |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def update_if_absent(
    self,
    session: SessionProtocol,
    model: Any,
    *,
    expected_version: int | None = None,
) -> bool:
    """Overwrite ``model``'s row unless another row holds one of its unique keys.

    Checks ``expected_version`` as :meth:`DAOPort.update` does.

    Returns:
        ``True`` when the row was written, ``False`` when another row holds
        a key.
    """
```

## NativeClaimPort

Bases: `Protocol`

A DAO that claims rows in one statement.

A DAO class subclasses this port when it implements :meth:`claim`. :meth:`protean.infra.dao.DAO.claim` calls it when the provider declares `DatabaseCapabilities.NATIVE_CLAIM`, and calls the portable claim otherwise.

A provider with transactions declares `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`. To declare `NATIVE_CLAIM` as well, its DAO class must override :meth:`claim_savepoint`. The `DAO` service raises `ConfigurationError` for a class that does not. With a savepoint, a claim inside a Unit of Work returns the aggregates the Unit of Work holds.

## claim

```
claim(session: SessionProtocol, criteria: Q, claim_fields: Mapping[str, Any], limit: int, order_by: Sequence[str] = (), hold_back: HoldBack | None = None) -> list[Any]
```

Claim rows as :meth:`protean.infra.dao.DAO.claim` promises.

Returns the claimed entities. `limit` is at least 1.

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `ValidationError` | A row's entity refuses claim_fields. Every row is unchanged, also when a caller inside a Unit of Work catches the error and commits. Outside a Unit of Work, the DAO service rolls back the session to undo the claim. Inside one, it rolls back the savepoint from :meth:claim_savepoint. On a provider that declares neither TRANSACTIONS nor SIMULATED_TRANSACTIONS, a rollback may undo nothing. This method then undoes its own writes before it raises, inside and outside a Unit of Work. |

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def claim(
    self,
    session: SessionProtocol,
    criteria: Q,
    claim_fields: Mapping[str, Any],
    limit: int,
    order_by: Sequence[str] = (),
    hold_back: HoldBack | None = None,
) -> list[Any]:
    """Claim rows as :meth:`protean.infra.dao.DAO.claim` promises.

    Returns the claimed entities. ``limit`` is at least 1.

    Raises:
        ValidationError: A row's entity refuses ``claim_fields``. Every row
            is unchanged, also when a caller inside a Unit of Work catches
            the error and commits. Outside a Unit of Work, the ``DAO``
            service rolls back the session to undo the claim. Inside one,
            it rolls back the savepoint from :meth:`claim_savepoint`. On a
            provider that declares neither ``TRANSACTIONS`` nor
            ``SIMULATED_TRANSACTIONS``, a rollback may undo nothing. This
            method then undoes its own writes before it raises, inside and
            outside a Unit of Work.
    """
```

## claim_savepoint

```
claim_savepoint(session: SessionProtocol) -> AbstractContextManager[object] | None
```

Return a savepoint for a claim inside a Unit of Work.

The savepoint opens when the block starts. It rolls back when the block raises.

A provider that declares `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` must override this method to declare `NATIVE_CLAIM`, and the override must return a savepoint and never `None`. On any other provider, `None`, the default, means the adapter offers no savepoint. The service then returns the entities from :meth:`claim` as they are.

Source code in `src/protean/port/dao.py`

```
def claim_savepoint(
    self, session: SessionProtocol
) -> AbstractContextManager[object] | None:
    """Return a savepoint for a claim inside a Unit of Work.

    The savepoint opens when the block starts. It rolls back when the
    block raises.

    A provider that declares ``TRANSACTIONS`` or
    ``SIMULATED_TRANSACTIONS`` must override this method to declare
    ``NATIVE_CLAIM``, and the override must return a savepoint and never
    ``None``. On any other provider, ``None``, the default, means the
    adapter offers no savepoint. The service then returns the entities
    from :meth:`claim` as they are.
    """
    return None
```

## ClaimCandidatesPort

Bases: `Protocol`

A DAO that leaves held rows out of a claim's candidate page.

A DAO class subclasses this port when it implements :meth:`claim_candidates`. The portable claim reads its pages through it when the provider declares `DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES` and the claim has a `hold_back`.

## claim_candidates

```
claim_candidates(session: SessionProtocol, criteria: Q, limit: int, offset: int, order_by: Sequence[str], hold_back: HoldBack) -> list[Any]
```

Read one page of claim candidates.

Returns up to `limit` entities matching `criteria` in `order_by` order, skipping the first `offset`, and leaves out rows that `hold_back` holds. It must not leave out a row that the claim could take.

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def claim_candidates(
    self,
    session: SessionProtocol,
    criteria: Q,
    limit: int,
    offset: int,
    order_by: Sequence[str],
    hold_back: HoldBack,
) -> list[Any]:
    """Read one page of claim candidates.

    Returns up to ``limit`` entities matching ``criteria`` in ``order_by``
    order, skipping the first ``offset``, and leaves out rows that
    ``hold_back`` holds. It must not leave out a row that the claim could
    take.
    """
```

## BoundedDeletePort

Bases: `Protocol`

A DAO that deletes up to `limit` rows in one operation.

A DAO class subclasses this port when it implements :meth:`delete_top`. :meth:`protean.infra.dao.DAO.delete_top` calls it when the provider declares `DatabaseCapabilities.BOUNDED_DELETE`, and calls the portable bounded delete otherwise.

## delete_top

```
delete_top(session: SessionProtocol, criteria: Q, limit: int, order_by: str | None = None) -> int
```

Delete rows as :meth:`protean.infra.dao.DAO.delete_top` promises.

`limit` is at least 1.

Source code in `src/protean/port/dao.py`

```
@abstractmethod
def delete_top(
    self,
    session: SessionProtocol,
    criteria: Q,
    limit: int,
    order_by: str | None = None,
) -> int:
    """Delete rows as :meth:`protean.infra.dao.DAO.delete_top` promises.

    ``limit`` is at least 1.
    """
```

## HoldBack

The rule by which :meth:`protean.infra.dao.DAO.claim` holds rows back.

The claim holds back a row behind earlier rows of its group. Two rows share a group when both match `applies`, their `group_by` columns are equal, and both match the same `lanes` entry. A grouped row is claimable only when the same call also claims all earlier rows of its group that match `holds`. Rows that do not match `applies` are never held and never hold another row. A caller of `claim` writes domain names, and an adapter receives the same rule with stored names.

| ATTRIBUTE  | DESCRIPTION                                                                                                                                                                                                                                                                                                      |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `group_by` | Names of the columns that must be equal for two rows to share a group. **TYPE:** `tuple[str, ...]`                                                                                                                                                                                                               |
| `applies`  | Rows that take part in grouping. It must require every group_by column to be non-null. Without that, rows with a NULL in a group_by column can share a group on a SQL adapter. **TYPE:** `Q`                                                                                                                     |
| `holds`    | Rows that still hold their group (for example, every status except "published"). It must match every row the claim's criteria match. It must also match every row after claim_fields are applied to it. A row that can still be claimed, or is claimed and not finished, holds the rows behind it. **TYPE:** `Q` |
| `order`    | Names of the columns, all ascending, that define "earlier" within a group. NULL sorts last. The last key must be unique so that the order is total. **TYPE:** `tuple[str, ...]`                                                                                                                                  |
| `lane_of`  | The same split as applies and lanes, computed from an entity's own values. Returns None when the row does not match applies, else the index of its entry in lanes (0 when lanes is empty). **TYPE:** \`Callable\[[Any], int                                                                                      |
| `lanes`    | Disjoint Q objects that together cover every grouped row. Rows in different lanes never share a group. Empty means one lane. **TYPE:** `tuple[Q, ...]`                                                                                                                                                           |

## DAO

Protean wraps each adapter DAO in the `DAO` service. A repository holds the service as `_dao`.

Entity operations on one entity class's rows, built on an adapter's `DAOPort`.

Each lifecycle method converts between entities and models, checks versions, tracks the Unit of Work, and calls the adapter in the session :meth:`session_scope` picks.

| ATTRIBUTE     | DESCRIPTION                                                                 |
| ------------- | --------------------------------------------------------------------------- |
| `schema_name` | The table, index or store key that holds the entity's rows. **TYPE:** `str` |
| `query`       | An empty QuerySet over the entity class, which a caller filters.            |

| PARAMETER  | DESCRIPTION                                                                                                       |
| ---------- | ----------------------------------------------------------------------------------------------------------------- |
| `domain`   | The domain this DAO belongs to. **TYPE:** `Domain`                                                                |
| `provider` | The database provider the adapter belongs to. It supplies standalone sessions and ends them. **TYPE:** `Database` |
| `adapter`  | The adapter's DAO for the entity class. **TYPE:** `DAOPort`                                                       |

| RAISES               | DESCRIPTION                                                                                                                                                                                                                                    |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError` | provider declares a flag in DatabaseCapabilities whose port adapter's class does not subclass. Or provider declares NATIVE_CLAIM with TRANSACTIONS or SIMULATED_TRANSACTIONS, and the class does not override NativeClaimPort.claim_savepoint. |

Source code in `src/protean/infra/dao.py`

```
def __init__(self, domain: Domain, provider: Database, adapter: DAOPort) -> None:
    _check_flag_ports(provider, adapter)

    self.domain = domain
    self.provider = provider
    self._adapter = adapter
    self.entity_cls: type[Entity | Projection] = adapter.entity_cls
    self.database_model_cls: type[DatabaseModelPort] = adapter.database_model_cls
    self.schema_name: str = adapter.schema_name
    self.query = QuerySet(self, domain, self.entity_cls)
    self._outside_uow = False
```

## query_names

```
query_names: QueryNames
```

The domain names a query can use, and the stored name of each.

## is_standalone

```
is_standalone: bool
```

Whether this DAO commits, rolls back and closes its own sessions.

A DAO does so when no Unit of Work is active, or when it came from :meth:`outside_uow`.

## session_scope

```
session_scope() -> Iterator[SessionProtocol]
```

Yield the session an operation runs in, and end it when standalone.

Inside a Unit of Work, unless this DAO came from :meth:`outside_uow`, it yields the Unit of Work's session for the provider and ends nothing: the Unit of Work commits or rolls it back.

Otherwise it yields a new session from the provider. When the block exits normally, it commits the session through the provider. When the block or the commit raises an `Exception`, it rolls the session back through the provider and re-raises. It always closes the session.

| RAISES             | DESCRIPTION                                                 |
| ------------------ | ----------------------------------------------------------- |
| `TransactionError` | The Unit of Work started in another domain than this DAO's. |

Source code in `src/protean/infra/dao.py`

```
@contextmanager
def session_scope(self) -> Iterator[SessionProtocol]:
    """Yield the session an operation runs in, and end it when standalone.

    Inside a Unit of Work, unless this DAO came from :meth:`outside_uow`,
    it yields the Unit of Work's session for the provider and ends
    nothing: the Unit of Work commits or rolls it back.

    Otherwise it yields a new session from the provider. When the block
    exits normally, it commits the session through the provider. When the
    block or the commit raises an ``Exception``, it rolls the session back
    through the provider and re-raises. It always closes the
    session.

    Raises:
        TransactionError: The Unit of Work started in another domain than
            this DAO's.
    """
    if not self.is_standalone:
        yield current_uow.get_session(self.provider.name, domain=self.domain)
        return

    session = self.provider._new_session()
    try:
        yield session
        self.provider._commit(session)
    except Exception:  # any failure rolls back, then re-raises
        self.provider._rollback(session)
        raise
    finally:
        session.close()
```

## flush

```
flush() -> None
```

Run the session's pending writes inside its transaction, without committing.

A caller flushes to write a parent row before the child rows that reference it. On the memory provider, the flush runs the checks of the Unit of Work's flush before commit and takes no hold of the provider lock.

| RAISES                 | DESCRIPTION                                       |
| ---------------------- | ------------------------------------------------- |
| `ExpectedVersionError` | The flush hit an optimistic-concurrency conflict. |

Source code in `src/protean/infra/dao.py`

```
def flush(self) -> None:
    """Run the session's pending writes inside its transaction, without committing.

    A caller flushes to write a parent row before the child rows that
    reference it. On the memory provider, the flush runs the checks of the
    Unit of Work's flush before commit and takes no hold of the provider
    lock.

    Raises:
        ExpectedVersionError: The flush hit an optimistic-concurrency
            conflict.
    """
    with self.session_scope() as session:
        self.provider._flush_early(session)
```

## track

```
track(entity: Entity) -> Entity
```

Return the instance that a load by this DAO returns for `entity`.

The instance is the aggregate the active Unit of Work already tracks, or `entity` itself. Inside a Unit of Work, the DAO registers an aggregate in it. Any other entity comes back unchanged.

Source code in `src/protean/infra/dao.py`

```
def track(self, entity: Entity) -> Entity:
    """Return the instance that a load by this DAO returns for ``entity``.

    The instance is the aggregate the active Unit of Work already tracks, or
    ``entity`` itself. Inside a Unit of Work, the DAO registers an aggregate
    in it. Any other entity comes back unchanged.
    """
    return dao_tracking.track(self, entity)
```

## tracked_instance

```
tracked_instance(entity: Entity) -> Aggregate | None
```

Return the Unit of Work's tracked instance of `entity`'s aggregate.

Returns `None` when this DAO works outside a Unit of Work, or the Unit of Work tracks no instance of the aggregate.

Source code in `src/protean/infra/dao.py`

```
def tracked_instance(self, entity: Entity) -> Aggregate | None:
    """Return the Unit of Work's tracked instance of ``entity``'s aggregate.

    Returns ``None`` when this DAO works outside a Unit of Work, or the Unit
    of Work tracks no instance of the aggregate.
    """
    return dao_tracking.tracked_instance(self, entity)
```

## outside_uow

```
outside_uow() -> DAO
```

Return a new DAO that works outside any active Unit of Work.

The new DAO uses the same provider and adapter. Each of its operations runs in its own session, which it commits and closes. The operations of this DAO still join the active Unit of Work.

Source code in `src/protean/infra/dao.py`

```
def outside_uow(self) -> DAO:
    """Return a new DAO that works outside any active Unit of Work.

    The new DAO uses the same provider and adapter. Each of its operations
    runs in its own session, which it commits and closes. The operations of
    this DAO still join the active Unit of Work.
    """
    standalone = DAO(self.domain, self.provider, self._adapter)
    standalone._outside_uow = True
    return standalone
```

## fetch

```
fetch(criteria: Q, *, offset: int = 0, limit: int = 10, order_by: Sequence[str] = (), with_total: bool = True, fields: list[str] | None = None) -> ResultSet
```

Return one page of the entities that match `criteria`.

The read runs in the session :meth:`session_scope` picks. The DAO marks each entity retrieved. Inside a Unit of Work, the DAO tracks each aggregate in it, or returns the instance the Unit of Work already tracks. With `fields` set, `items` holds read-only `Record` objects with those fields, and the DAO tracks nothing. An empty `fields` selects nothing and returns full entities. When `with_total` is `False`, the adapter need not compute `total`.

| RAISES     | DESCRIPTION                                                                                    |
| ---------- | ---------------------------------------------------------------------------------------------- |
| `KeyError` | criteria, order_by or fields names something other than a stored attribute by its domain name. |

Source code in `src/protean/infra/dao.py`

```
def fetch(
    self,
    criteria: Q,
    *,
    offset: int = 0,
    limit: int = 10,
    order_by: Sequence[str] = (),
    with_total: bool = True,
    fields: list[str] | None = None,
) -> ResultSet:
    """Return one page of the entities that match ``criteria``.

    The read runs in the session :meth:`session_scope` picks. The DAO marks
    each entity retrieved. Inside a Unit of Work, the DAO tracks each
    aggregate in it, or returns the instance the Unit of Work already
    tracks. With ``fields`` set, ``items`` holds read-only ``Record``
    objects with those fields, and the DAO tracks nothing. An empty
    ``fields`` selects nothing and returns full entities. When
    ``with_total`` is ``False``, the adapter need not compute ``total``.

    Raises:
        KeyError: ``criteria``, ``order_by`` or ``fields`` names something
            other than a stored attribute by its domain name.
    """
    return dao_read.fetch(
        self,
        self._stored_criteria(criteria),
        offset=offset,
        limit=limit,
        order_by=order_by,
        with_total=with_total,
        fields=fields,
    )
```

## count

```
count(criteria: Q) -> int
```

Return the number of rows that match `criteria`.

Source code in `src/protean/infra/dao.py`

```
def count(self, criteria: Q) -> int:
    """Return the number of rows that match ``criteria``."""
    return dao_read.count(self, self._stored_criteria(criteria))
```

## raw

```
raw(query: Any, data: Any = None) -> ResultSet
```

Run `query` through the adapter's `raw` and return the entities.

The DAO tracks the entities in the Unit of Work as :meth:`fetch` does.

| RAISES                | DESCRIPTION                                                                                       |
| --------------------- | ------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | data is neither None nor a mapping.                                                               |
| `NotSupportedError`   | The provider does not declare RAW_QUERIES, or the adapter cannot bind data and data is not empty. |

Source code in `src/protean/infra/dao.py`

```
def raw(self, query: Any, data: Any = None) -> ResultSet:
    """Run ``query`` through the adapter's ``raw`` and return the entities.

    The DAO tracks the entities in the Unit of Work as :meth:`fetch` does.

    Raises:
        IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
        NotSupportedError: The provider does not declare ``RAW_QUERIES``, or
            the adapter cannot bind ``data`` and ``data`` is not empty.
    """
    return dao_read.raw(self, query, data)
```

## has_table

```
has_table() -> bool
```

Return whether the adapter's table, collection or index exists.

Source code in `src/protean/infra/dao.py`

```
def has_table(self) -> bool:
    """Return whether the adapter's table, collection or index exists."""
    return self._adapter.has_table()
```

## update_all

```
update_all(criteria: Q, values: Mapping[str, Any]) -> int
```

Write `values` to every row that matches `criteria`.

.. warning::

```
This is an **internal framework method** reserved for
infrastructure needs (outbox, projection rebuilds). It bypasses
domain validation, invariants, and the Unit of Work's tracking.
Do not call it from domain-level code.
```

The match and the write run inside the adapter's `claim_lock()`. On the memory provider, no claim commits between them when this method is called outside a Unit of Work. Inside a Unit of Work, the write commits with the Unit of Work, after the lock is released. On the memory provider, the flush or commit then raises :class:`~protean.exceptions.ExpectedVersionError` when another session changed or deleted a written row in the meantime.

| RETURNS | DESCRIPTION                                                 |
| ------- | ----------------------------------------------------------- |
| `int`   | The number of rows that matched criteria. The Elasticsearch |
| `int`   | adapter returns 0 when values is empty.                     |

Source code in `src/protean/infra/dao.py`

```
def update_all(self, criteria: Q, values: Mapping[str, Any]) -> int:
    """Write ``values`` to every row that matches ``criteria``.

    .. warning::

        This is an **internal framework method** reserved for
        infrastructure needs (outbox, projection rebuilds). It bypasses
        domain validation, invariants, and the Unit of Work's tracking.
        Do not call it from domain-level code.

    The match and the write run inside the adapter's ``claim_lock()``.
    On the memory provider, no claim commits between them when this
    method is called outside a Unit of Work. Inside a Unit of Work, the
    write commits with the Unit of Work, after the lock is released. On
    the memory provider, the flush or commit then raises
    :class:`~protean.exceptions.ExpectedVersionError` when another session
    changed or deleted a written row in the meantime.

    Returns:
        The number of rows that matched ``criteria``. The Elasticsearch
        adapter returns ``0`` when ``values`` is empty.
    """
    with self._adapter.claim_lock():
        return self._update_all_unlocked(criteria, values)
```

## delete_all

```
delete_all(criteria: Q | None = None) -> int
```

Delete every row that matches `criteria`, or every row when it is `None`.

.. warning::

```
This is an **internal framework method** reserved for
infrastructure needs (outbox, projection rebuilds, table cleanup).
It bypasses domain validation, invariants, and the Unit of Work's
tracking. Do not call it from domain-level code.
```

| RETURNS | DESCRIPTION                               |
| ------- | ----------------------------------------- |
| `int`   | The number of rows that matched criteria. |

| RAISES      | DESCRIPTION                                |
| ----------- | ------------------------------------------ |
| `Exception` | The adapter's error, logged and re-raised. |

Source code in `src/protean/infra/dao.py`

```
def delete_all(self, criteria: Q | None = None) -> int:
    """Delete every row that matches ``criteria``, or every row when it is ``None``.

    .. warning::

        This is an **internal framework method** reserved for
        infrastructure needs (outbox, projection rebuilds, table cleanup).
        It bypasses domain validation, invariants, and the Unit of Work's
        tracking. Do not call it from domain-level code.

    Returns:
        The number of rows that matched ``criteria``.

    Raises:
        Exception: The adapter's error, logged and re-raised.
    """
    if criteria is not None:
        criteria = self._stored_criteria(criteria)
    return dao_write.delete_all(self, criteria)
```

## claim

```
claim(criteria: Q, claim_fields: Mapping[str, Any], limit: int, order_by: str | Sequence[str] | None = None, hold_back: HoldBack | None = None) -> list[Entity]
```

Claim up to `limit` rows that match `criteria` and return them.

Each claimed row gets `claim_fields` written to it, and the returned entities show that post-claim state. The claim is committed before the method returns, so call it **outside** an active Unit of Work. Inside one, the write waits for the Unit of Work to commit, and other workers do not see the claim until then.

Inside a Unit of Work, a claim returns the instance the Unit of Work holds for an aggregate, and the Unit of Work tracks an aggregate the claim loads first. A held aggregate's row is not claimed when its stored `_version` differs from the held one. Two kinds of claim differ: a claim on a DAO from :meth:`outside_uow`, and a native claim with no savepoint. A claim on a DAO from :meth:`outside_uow` returns new instances and skips the version check.

A provider that declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` must supply `claim_savepoint()` on its DAO class. On a provider with neither transaction flag, a native claim with no savepoint returns the adapter's entities as they are. Inside a Unit of Work, that claim can take a held aggregate's row at any version, and the Unit of Work does not track the returned entities.

The PostgreSQL claim binds parameters for each aggregate of the class that the Unit of Work holds, and PostgreSQL refuses a statement with more than 65,535 parameters.

Every implementation keeps these promises:

- No two callers claim the same row. A caller that loses a race for a row does not get it.
- With `hold_back`, a grouped row is claimed only when every earlier row of its group that matches `hold_back.holds` is claimed by the same call. A row locked by another caller holds the rows behind it.
- On an aggregate, each claimed row's `_version` advances by one, and the returned entity carries the new version, so it can be saved as it is. A later claim of the row advances the version again, and the repository's version check then refuses a save of the entity the earlier claim returned.

`claim_fields` must make a claimed row stop matching `criteria`, and must leave out the identifier. The call may wait briefly on a row another caller has locked. How a lost race shows up depends on the backend; see ADR-0013.

| PARAMETER      | DESCRIPTION                                                                                                                                       |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `criteria`     | Selects the rows that can be claimed. **TYPE:** `Q`                                                                                               |
| `claim_fields` | Values to write on each claimed row. **TYPE:** `Mapping[str, Any]`                                                                                |
| `limit`        | The most rows to claim. 0 or less claims none. **TYPE:** `int`                                                                                    |
| `order_by`     | A key, or a list of keys applied in turn, such as ["-priority", "created_at"]. A - prefix sorts that key descending. **TYPE:** \`str              |
| `hold_back`    | Keeps a grouped row back until the earlier rows of its group are claimed with it. None claims the top rows with no grouping. **TYPE:** \`HoldBack |

| RETURNS        | DESCRIPTION                                      |
| -------------- | ------------------------------------------------ |
| `list[Entity]` | The claimed entities, with claim_fields applied. |

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `KeyError`        | A name in criteria, claim_fields, order_by or hold_back is no domain name of a stored attribute.                                                                                                                                                                                                                                                                                                                                                                          |
| `ValidationError` | A row's entity refuses claim_fields, such as a value object that misses a required attribute. That row is unchanged. With the native claim no row is claimed. The portable claim keeps the rows it claimed before. Inside a Unit of Work, a native claim with a savepoint also undoes each save that an invariant made on the same database during the claim. A saved aggregate that the Unit of Work held before the claim goes back to its state from before the claim. |

Source code in `src/protean/infra/dao.py`

```
def claim(
    self,
    criteria: Q,
    claim_fields: Mapping[str, Any],
    limit: int,
    order_by: str | Sequence[str] | None = None,
    hold_back: HoldBack | None = None,
) -> list[Entity]:
    """Claim up to ``limit`` rows that match ``criteria`` and return them.

    Each claimed row gets ``claim_fields`` written to it, and the returned
    entities show that post-claim state. The claim is committed before the
    method returns, so call it **outside** an active Unit of Work. Inside
    one, the write waits for the Unit of Work to commit, and other workers
    do not see the claim until then.

    Inside a Unit of Work, a claim returns the instance the Unit of Work
    holds for an aggregate, and the Unit of Work tracks an aggregate the
    claim loads first. A held aggregate's row is not claimed when its stored
    ``_version`` differs from the held one. Two kinds of claim differ: a
    claim on a DAO from :meth:`outside_uow`, and a native claim with no
    savepoint. A claim on a DAO from :meth:`outside_uow` returns new
    instances and skips the version check.

    A provider that declares ``NATIVE_CLAIM`` with ``TRANSACTIONS`` or
    ``SIMULATED_TRANSACTIONS`` must supply ``claim_savepoint()`` on its DAO
    class. On a provider with neither transaction flag, a native claim with
    no savepoint returns the adapter's entities as they are. Inside a Unit
    of Work, that claim can take a held aggregate's row at any version, and
    the Unit of Work does not track the returned entities.

    The PostgreSQL claim binds parameters for each aggregate of the class
    that the Unit of Work holds, and PostgreSQL refuses a statement with
    more than 65,535 parameters.

    Every implementation keeps these promises:

    - No two callers claim the same row. A caller that loses a race for a
      row does not get it.
    - With ``hold_back``, a grouped row is claimed only when every earlier
      row of its group that matches ``hold_back.holds`` is claimed by the
      same call. A row locked by another caller holds the rows behind it.
    - On an aggregate, each claimed row's ``_version`` advances by one,
      and the returned entity carries the new version, so it can be saved
      as it is. A later claim of the row advances the version again, and
      the repository's version check then refuses a save of the entity
      the earlier claim returned.

    ``claim_fields`` must make a claimed row stop matching ``criteria``,
    and must leave out the identifier.
    The call may wait briefly on a row another caller has locked. How a
    lost race shows up depends on the backend; see ADR-0013.

    Args:
        criteria: Selects the rows that can be claimed.
        claim_fields: Values to write on each claimed row.
        limit: The most rows to claim. ``0`` or less claims none.
        order_by: A key, or a list of keys applied in turn, such as
            ``["-priority", "created_at"]``. A ``-`` prefix sorts that key
            descending.
        hold_back: Keeps a grouped row back until the earlier rows of its
            group are claimed with it. ``None`` claims the top rows with no
            grouping.

    Returns:
        The claimed entities, with ``claim_fields`` applied.

    Raises:
        KeyError: A name in ``criteria``, ``claim_fields``, ``order_by`` or
            ``hold_back`` is no domain name of a stored attribute.
        ValidationError: A row's entity refuses ``claim_fields``, such as
            a value object that misses a required attribute. That row is
            unchanged. With the native claim no row is claimed. The
            portable claim keeps the rows it claimed before. Inside a Unit
            of Work, a native claim with a savepoint also undoes each save
            that an invariant made on the same database during the claim. A
            saved aggregate that the Unit of Work held before the claim goes
            back to its state from before the claim.
    """
    names = self.query_names
    order = _order_keys(order_by)
    # Every name is checked before the claim reads a row, so a bad name
    # raises when no row matches too.
    stored_criteria = self._stored_criteria(criteria)
    stored_order = tuple(names.stored_sort_keys(order))
    for name in claim_fields:
        names.resolve(name)
    stored_hold_back = names.stored_hold_back(hold_back) if hold_back else None
    if limit <= 0:
        return []

    if _uses_adapter_operation(self, DatabaseCapabilities.NATIVE_CLAIM):
        adapter = cast(NativeClaimPort, self._adapter)
        # The statement and each held instance read the values, and an
        # iterator gives its items once.
        fields = {name: _materialized(v) for name, v in claim_fields.items()}
        values = names.stored_values(self.query._stored_form_values(fields))
        # ``_write_scope`` records the claim as a write of the Unit of Work.
        written = (
            frozenset()
            if self.is_standalone
            else current_uow._written_classes(self.provider.name)
        )
        with self._write_scope() as session:

            def run_claim(rows: Q) -> list[Any]:
                return adapter.claim(
                    session, rows, values, limit, stored_order, stored_hold_back
                )

            savepoint = (
                None if self.is_standalone else adapter.claim_savepoint(session)
            )
            if savepoint is None:
                return run_claim(stored_criteria)
            with current_uow._undo_write_records_on_failure(
                self.provider.name, written
            ):
                return _claim_in_savepoint(
                    self, savepoint, run_claim, stored_criteria, fields
                )
    # The portable claim queries through this DAO, which translates again, so
    # it takes the domain names. It converts ``claim_fields`` when it
    # writes them.
    return portable_claim(self, criteria, claim_fields, limit, order, hold_back)
```

## delete_top

```
delete_top(criteria: Q, limit: int, order_by: str | None = None) -> int
```

Delete up to `limit` rows that match `criteria`.

Large cleanups use this to delete in fixed-size batches.

.. warning::

```
Like :meth:`delete_all`, this is an **internal framework method**
reserved for infrastructure needs (outbox cleanup, table pruning).
It bypasses domain validation, invariants, and the Unit of Work's
tracking. Do not call it from domain-level code.
```

| PARAMETER  | DESCRIPTION                                                                          |
| ---------- | ------------------------------------------------------------------------------------ |
| `criteria` | Selects the rows that can be deleted. **TYPE:** `Q`                                  |
| `limit`    | The most rows to delete. 0 or less deletes none. **TYPE:** `int`                     |
| `order_by` | One sort key, such as "-priority", that decides which rows go first. **TYPE:** \`str |

| RETURNS | DESCRIPTION                                |
| ------- | ------------------------------------------ |
| `int`   | The number of rows deleted, at most limit. |

| RAISES     | DESCRIPTION                                                             |
| ---------- | ----------------------------------------------------------------------- |
| `KeyError` | A name in criteria or order_by is no domain name of a stored attribute. |

Source code in `src/protean/infra/dao.py`

```
def delete_top(
    self,
    criteria: Q,
    limit: int,
    order_by: str | None = None,
) -> int:
    """Delete up to ``limit`` rows that match ``criteria``.

    Large cleanups use this to delete in fixed-size batches.

    .. warning::

        Like :meth:`delete_all`, this is an **internal framework method**
        reserved for infrastructure needs (outbox cleanup, table pruning).
        It bypasses domain validation, invariants, and the Unit of Work's
        tracking. Do not call it from domain-level code.

    Args:
        criteria: Selects the rows that can be deleted.
        limit: The most rows to delete. ``0`` or less deletes none.
        order_by: One sort key, such as ``"-priority"``, that decides which
            rows go first.

    Returns:
        The number of rows deleted, at most ``limit``.

    Raises:
        KeyError: A name in ``criteria`` or ``order_by`` is no domain name
            of a stored attribute.
    """
    # As in ``claim()``, a bad name raises when no row can be deleted too.
    stored_criteria = self._stored_criteria(criteria)
    stored_order = None
    if order_by:
        [stored_order] = self.query_names.stored_sort_keys([order_by])
    if limit <= 0:
        return 0

    if _uses_adapter_operation(self, DatabaseCapabilities.BOUNDED_DELETE):
        adapter = cast(BoundedDeletePort, self._adapter)
        with self._write_scope() as session:
            return adapter.delete_top(session, stored_criteria, limit, stored_order)
    return portable_delete_top(self, criteria, limit, order_by)
```

## get

```
get(identifier: Any) -> Entity
```

Return the one entity whose identity is `identifier`.

| RAISES                | DESCRIPTION                              |
| --------------------- | ---------------------------------------- |
| `ObjectNotFoundError` | No entity has the identifier.            |
| `TooManyObjectsError` | More than one entity has the identifier. |

Source code in `src/protean/infra/dao.py`

```
def get(self, identifier: Any) -> Entity:
    """Return the one entity whose identity is ``identifier``.

    Raises:
        ObjectNotFoundError: No entity has the identifier.
        TooManyObjectsError: More than one entity has the identifier.
    """
    return dao_read.get(self, identifier)
```

## find_by

```
find_by(**kwargs: Any) -> Entity
```

Return the one entity whose attributes equal `kwargs`.

| RAISES                | DESCRIPTION                   |
| --------------------- | ----------------------------- |
| `ObjectNotFoundError` | No entity matches.            |
| `TooManyObjectsError` | More than one entity matches. |

Source code in `src/protean/infra/dao.py`

```
def find_by(self, **kwargs: Any) -> Entity:
    """Return the one entity whose attributes equal ``kwargs``.

    Raises:
        ObjectNotFoundError: No entity matches.
        TooManyObjectsError: More than one entity matches.
    """
    return dao_read.find_by(self, **kwargs)
```

## exists

```
exists(excludes_: dict[str, Any], **filters: Any) -> bool
```

Return whether any entity matches `filters` and none of `excludes_`.

Source code in `src/protean/infra/dao.py`

```
def exists(self, excludes_: dict[str, Any], **filters: Any) -> bool:
    """Return whether any entity matches ``filters`` and none of ``excludes_``."""
    return dao_read.exists(self, excludes_, **filters)
```

## create

```
create(*args: Any, **kwargs: Any) -> Entity
```

Build an entity from `kwargs` and write it as a new row.

Inside a Unit of Work, the DAO tracks an aggregate in it as saved, unless this DAO came from `outside_uow()`.

| RAISES            | DESCRIPTION                                                         |
| ----------------- | ------------------------------------------------------------------- |
| `TypeError`       | A positional argument is passed.                                    |
| `ValidationError` | A field value fails validation, or a unique field's value is taken. |

Source code in `src/protean/infra/dao.py`

```
def create(self, *args: Any, **kwargs: Any) -> Entity:
    """Build an entity from ``kwargs`` and write it as a new row.

    Inside a Unit of Work, the DAO tracks an aggregate in it as saved,
    unless this DAO came from ``outside_uow()``.

    Raises:
        TypeError: A positional argument is passed.
        ValidationError: A field value fails validation, or a unique
            field's value is taken.
    """
    return dao_write.create(self, *args, **kwargs)
```

## apply_pre_persist_hooks

```
apply_pre_persist_hooks(entity_obj: Any) -> None
```

Stamp lifecycle timestamp fields, then run aggregate enrichers.

The stamp sets the `timestamp(on="save")` fields.

Enrichers run only on aggregates the user registered. They never run on the framework's internal aggregates, such as outbox rows.

The `@invariant.pre` checks do not run on these writes. On an aggregate, the post-invariants run once after the stamping and once after each enricher. When a check fails, or a hook raises, that hook's writes are undone and the save aborts. A failed check raises a `ValidationError` whose `location` names the hook. A `ValidationError` the hook raises gets that `location` only when it has none. Any other exception propagates as it was raised.

`save` calls this unless `apply_hooks=False`. A caller that must run the hooks earlier than the write (so a raising enricher fails before any other store is touched) calls it directly and then saves with `apply_hooks=False`.

Source code in `src/protean/infra/dao.py`

```
def apply_pre_persist_hooks(self, entity_obj: Any) -> None:
    """Stamp lifecycle timestamp fields, then run aggregate enrichers.

    The stamp sets the ``timestamp(on="save")`` fields.

    Enrichers run only on aggregates the user registered. They never run on
    the framework's internal aggregates, such as outbox rows.

    The ``@invariant.pre`` checks do not run on these writes. On an
    aggregate, the post-invariants run once after the stamping and once
    after each enricher. When a check fails, or a hook raises, that
    hook's writes are undone and the save aborts. A failed check
    raises a ``ValidationError`` whose ``location`` names the hook. A
    ``ValidationError`` the hook raises gets that ``location`` only when
    it has none. Any other exception propagates as it was raised.

    ``save`` calls this unless ``apply_hooks=False``. A caller that must run
    the hooks earlier than the write (so a raising enricher fails before any
    other store is touched) calls it directly and then saves with
    ``apply_hooks=False``.
    """
    dao_write.apply_pre_persist_hooks(self, entity_obj)
```

## save

```
save(entity_obj: Any, *, apply_hooks: bool = True) -> Any
```

Write a fully formed entity: insert it when never saved, else update it.

| PARAMETER     | DESCRIPTION                                                                                                                                                                                                                                                          |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `entity_obj`  | The entity to persist. **TYPE:** `Any`                                                                                                                                                                                                                               |
| `apply_hooks` | False skips the pre-persist hooks, which set the timestamp(on="save") fields and run aggregate enrichers. A bulk migration passes False to keep audit fields unchanged. The optimistic-concurrency version check still applies. **TYPE:** `bool` **DEFAULT:** `True` |

| RETURNS | DESCRIPTION       |
| ------- | ----------------- |
| `Any`   | The saved entity. |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                  |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | The entity's aggregate is inside an open atomic_change block. Also raised inside a pre invariant that a write to the aggregate runs, and inside a post invariant that assigning one child, changing a child list or ending an atomic_change block runs. Nothing is written and no hook runs. |
| `ValidationError`     | A field value or a uniqueness constraint fails validation.                                                                                                                                                                                                                                   |

Source code in `src/protean/infra/dao.py`

```
def save(self, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
    """Write a fully formed entity: insert it when never saved, else update it.

    Args:
        entity_obj: The entity to persist.
        apply_hooks: ``False`` skips the pre-persist hooks, which set
            the ``timestamp(on="save")`` fields and run aggregate enrichers. A bulk migration passes
            ``False`` to keep audit fields unchanged. The
            optimistic-concurrency version check still applies.

    Returns:
        The saved entity.

    Raises:
        IncorrectUsageError: The entity's aggregate is inside an open
            ``atomic_change`` block. Also raised inside a ``pre`` invariant that a
            write to the aggregate runs, and inside a ``post`` invariant that assigning
            one child, changing a child list or ending an
            ``atomic_change`` block runs.
            Nothing is written and no hook runs.
        ValidationError: A field value or a uniqueness constraint fails
            validation.
    """
    return dao_write.save(self, entity_obj, apply_hooks=apply_hooks)
```

## save_if_absent

```
save_if_absent(entity_obj: Any, *, apply_hooks: bool = True) -> Any
```

Save `entity_obj` unless another row already holds its unique key.

The unique key is the values of the fields of each `Index` declared with `unique=True` and no `where` predicate. This method does not check an index with a `None` among those values, and leaves such a row to the database's own rule for NULLs. When the entity declares no such index, this is :meth:`save`.

When the provider declares `INSERT_IF_ABSENT`, the adapter checks the key and writes the row in one step. A writer that loses a race then also gets `None`. The write runs inside the adapter's `claim_lock()`. A key field declared `unique=True` fails its own check before the write. The method then returns `None` on that `ValidationError` when another row holds the key. The pre-persist hooks run before the adapter checks the key. On `None`, the entity keeps its `timestamp(on="save")` values and its enrichers' changes. The method restores only the aggregate's version.

Inside a Unit of Work the memory adapter only stages the row. Another session can commit a row with the same key first, after this method has returned the entity. When the entity is an aggregate that holds events, the session's next flush then raises `ExpectedVersionError`. That flush is the commit's own, or an earlier one, such as the one a repository runs to save an aggregate's child entities. The Unit of Work rolls back and appends none of its events. A `@handle` method re-runs on that error under the `server.version_retry` setting, and this method then returns `None`. Otherwise the commit drops this row and records it in the session's `dropped_rows`. The commit drops the row and keeps the events when a write on the same thread commits the key after the Unit of Work's flush.

Otherwise this method checks for the key, then saves. Two writers that check at the same moment can both pass the check. A store with a unique index on the key then rejects the second write with its own error. A store with no such index, such as Elasticsearch, keeps both rows.

| PARAMETER     | DESCRIPTION                                                |
| ------------- | ---------------------------------------------------------- |
| `entity_obj`  | The entity to persist. **TYPE:** `Any`                     |
| `apply_hooks` | Passed to :meth:save. **TYPE:** `bool` **DEFAULT:** `True` |

| RETURNS | DESCRIPTION                                                      |
| ------- | ---------------------------------------------------------------- |
| `Any`   | The saved entity, or None when another row holds the unique key. |
| `Any`   | Nothing is written in that case.                                 |

| RAISES                 | DESCRIPTION                                                                                                                                                                                                                                                                                                             |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError`  | The entity's aggregate is inside an open atomic_change block. Also raised inside a pre invariant that a write to the aggregate runs, and inside a post invariant that assigning one child, changing a child list or ending an atomic_change block runs. Nothing is written, even when another row holds the unique key. |
| `ValidationError`      | save rejected the entity, and no other row holds the unique key.                                                                                                                                                                                                                                                        |
| `ExpectedVersionError` | The stored version of a saved aggregate differs from the version it was loaded at. On a SQL provider, also when an earlier write in the session is stale, because this method flushes the session first.                                                                                                                |

Source code in `src/protean/infra/dao.py`

```
def save_if_absent(self, entity_obj: Any, *, apply_hooks: bool = True) -> Any:
    """Save ``entity_obj`` unless another row already holds its unique key.

    The unique key is the values of the fields of each ``Index`` declared
    with ``unique=True`` and no ``where`` predicate. This method does not
    check an index with a ``None`` among those values, and leaves such a
    row to the database's own rule for NULLs. When the entity declares no
    such index, this is :meth:`save`.

    When the provider declares ``INSERT_IF_ABSENT``, the adapter checks the
    key and writes the row in one step. A writer that loses a race then also
    gets ``None``. The write runs inside the adapter's ``claim_lock()``. A
    key field declared ``unique=True`` fails its own check before the
    write. The method then returns ``None`` on that ``ValidationError`` when
    another row holds the key. The pre-persist hooks run before the adapter
    checks the key. On ``None``, the entity keeps its
    ``timestamp(on="save")`` values and its enrichers' changes. The method restores only the aggregate's
    version.

    Inside a Unit of Work the memory adapter only stages the row. Another
    session can commit a row with the same key first, after this method has
    returned the entity. When the entity is an aggregate that holds events,
    the session's next flush then raises ``ExpectedVersionError``. That
    flush is the commit's own, or an earlier one, such as the one a
    repository runs to save an aggregate's child entities. The Unit of Work
    rolls back and appends none of its events. A ``@handle`` method re-runs
    on that error under the ``server.version_retry`` setting, and this
    method then returns ``None``. Otherwise the commit drops this row and
    records it in the session's ``dropped_rows``. The commit drops the row
    and keeps the events when a write on the same thread commits the key
    after the Unit of Work's flush.

    Otherwise this method checks for the key, then saves. Two writers that
    check at the same moment can both pass the check. A store with a unique
    index on the key then rejects the second write with its own error. A
    store with no such index, such as Elasticsearch, keeps both rows.

    Args:
        entity_obj: The entity to persist.
        apply_hooks: Passed to :meth:`save`.

    Returns:
        The saved entity, or ``None`` when another row holds the unique key.
        Nothing is written in that case.

    Raises:
        IncorrectUsageError: The entity's aggregate is inside an open
            ``atomic_change`` block. Also raised inside a ``pre`` invariant that a
            write to the aggregate runs, and inside a ``post`` invariant that assigning
            one child, changing a child list or ending an
            ``atomic_change`` block runs.
            Nothing is written, even when another row holds the unique key.
        ValidationError: ``save`` rejected the entity, and no other row
            holds the unique key.
        ExpectedVersionError: The stored version of a saved aggregate
            differs from the version it was loaded at. On a SQL provider,
            also when an earlier write in the session is stale, because
            this method flushes the session first.
    """
    return dao_write.save_if_absent(self, entity_obj, apply_hooks=apply_hooks)
```

## update

```
update(entity_obj: Any, *data: Any, apply_hooks: bool = True, **kwargs: Any) -> Entity
```

Apply a field patch to an existing entity and persist it.

.. deprecated:: 0.18.0 The patch-and-persist path is deprecated and is removed in v0.20.0. Load the aggregate, invoke a behaviour method that applies the change, and persist it with `repository.add()` instead.

Applies the values, checks uniqueness, then persists the entity the way :meth:`save` does. An aggregate update advances its version, sets the `timestamp(on="save")` fields, and runs pre-persist enrichers.

Takes the values as a dictionary or as keyword arguments::

```
>>> dao.update(user, {'age': 10})
>>> dao.update(user, age=10)
```

`apply_hooks` is a reserved keyword argument. To patch a field named `apply_hooks`, use the dictionary form (`dao.update(user, {'apply_hooks': ...})`).

| PARAMETER     | DESCRIPTION                                                                                                                                                                             |
| ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `entity_obj`  | The persisted entity to update. **TYPE:** `Any`                                                                                                                                         |
| `*data`       | A dictionary of values to apply. **TYPE:** `Any` **DEFAULT:** `()`                                                                                                                      |
| `apply_hooks` | When False, skip the pre-persist hooks (timestamp stamping and enrichers). The optimistic-concurrency version check still applies. See :meth:save. **TYPE:** `bool` **DEFAULT:** `True` |
| `**kwargs`    | Values to apply, as keyword arguments. **TYPE:** `Any` **DEFAULT:** `{}`                                                                                                                |

| RETURNS  | DESCRIPTION         |
| -------- | ------------------- |
| `Entity` | The updated entity. |

| RAISES                 | DESCRIPTION                                                                                                                                                                                                                                                                            |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError`  | The entity's aggregate is inside an open atomic_change block. Also raised inside a pre invariant that a write to the aggregate runs, and inside a post invariant that assigning one child, changing a child list or ending an atomic_change block runs. Nothing is applied or written. |
| `ObjectNotFoundError`  | entity_obj was never persisted.                                                                                                                                                                                                                                                        |
| `TransactionError`     | The Unit of Work started in another domain than this DAO's. Nothing is applied or written.                                                                                                                                                                                             |
| `ValidationError`      | A field value or a uniqueness constraint fails validation.                                                                                                                                                                                                                             |
| `ExpectedVersionError` | The stored aggregate has a newer version.                                                                                                                                                                                                                                              |

Source code in `src/protean/infra/dao.py`

```
@deprecated_from_registry("dao_update")
def update(
    self,
    entity_obj: Any,
    *data: Any,
    apply_hooks: bool = True,
    **kwargs: Any,
) -> Entity:
    """Apply a field patch to an existing entity and persist it.

    .. deprecated:: 0.18.0
        The patch-and-persist path is deprecated and is removed in v0.20.0.
        Load the aggregate, invoke a behaviour method that applies the
        change, and persist it with ``repository.add()`` instead.

    Applies the values, checks uniqueness, then persists the entity the
    way :meth:`save` does. An aggregate update advances its version, sets
    the ``timestamp(on="save")`` fields, and runs pre-persist enrichers.

    Takes the values as a dictionary or as keyword arguments::

        >>> dao.update(user, {'age': 10})
        >>> dao.update(user, age=10)

    ``apply_hooks`` is a reserved keyword argument. To patch a field named
    ``apply_hooks``, use the dictionary form
    (``dao.update(user, {'apply_hooks': ...})``).

    Args:
        entity_obj: The persisted entity to update.
        *data: A dictionary of values to apply.
        apply_hooks: When ``False``, skip the pre-persist hooks
            (timestamp stamping and enrichers). The optimistic-concurrency
            version check still applies. See :meth:`save`.
        **kwargs: Values to apply, as keyword arguments.

    Returns:
        The updated entity.

    Raises:
        IncorrectUsageError: The entity's aggregate is inside an open
            ``atomic_change`` block. Also raised inside a ``pre`` invariant that a
            write to the aggregate runs, and inside a ``post`` invariant that assigning
            one child, changing a child list or ending an
            ``atomic_change`` block runs.
            Nothing is applied or written.
        ObjectNotFoundError: ``entity_obj`` was never persisted.
        TransactionError: The Unit of Work started in another domain than
            this DAO's. Nothing is applied or written.
        ValidationError: A field value or a uniqueness constraint fails
            validation.
        ExpectedVersionError: The stored aggregate has a newer version.
    """
    return self._apply_update(entity_obj, *data, apply_hooks=apply_hooks, **kwargs)
```

## delete

```
delete(entity_obj: Any) -> Any
```

Delete `entity_obj`'s row unless it is destroyed, then mark it destroyed.

| RETURNS | DESCRIPTION |
| ------- | ----------- |
| `Any`   | The entity. |

| RAISES      | DESCRIPTION                                |
| ----------- | ------------------------------------------ |
| `Exception` | The adapter's error, logged and re-raised. |

Source code in `src/protean/infra/dao.py`

```
def delete(self, entity_obj: Any) -> Any:
    """Delete ``entity_obj``'s row unless it is destroyed, then mark it destroyed.

    Returns:
        The entity.

    Raises:
        Exception: The adapter's error, logged and re-raised.
    """
    return dao_write.delete(self, entity_obj)
```

## LookupPort

Bases: `Protocol`

One comparison in a filter, such as `name == "John"`.

`source` is the left side of the comparison and `target` the right side. The SQL and Elasticsearch lookups receive a stored name as `source`, and the memory lookups receive the stored value of that field.

How a lookup becomes a query is private to the adapter that runs it. An adapter's lookup base class subclasses this Protocol explicitly, and the base class constructor sets `source`, `target` and `database_model_cls`. The Protocol supplies no constructor body, so a subclass without its own constructor builds without these attributes.

Source code in `src/protean/port/dao.py`

```
def __init__(
    self,
    source: Any,
    target: Any,
    *,
    database_model_cls: type[DatabaseModelPort] | None = None,
) -> None: ...
```

## lookup_name

```
lookup_name: str
```

The name a filter key uses after `__`, such as `"icontains"`.

## REQUIRED_LOOKUPS

```
REQUIRED_LOOKUPS: frozenset[str] = frozenset({'exact', 'iexact', 'contains', 'icontains', 'startswith', 'endswith', 'gt', 'gte', 'lt', 'lte', 'in', 'isnull'})
```

The lookup names every database provider registers. The provider registry raises `ConfigurationError` for a provider class that lacks any of them.
