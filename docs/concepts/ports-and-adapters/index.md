# Ports & Adapters Architecture

A core principle of Protean is to keep the domain separate from the underlying
infrastructure. Because of this separation, you can write and test your models
before you choose any technology, and add the component for that technology
when you are ready. This lets you delay your decision on technology until
[the last responsible moment](https://blog.codinghorror.com/the-last-responsible-moment/),
the latest point at which you can still decide without closing off options.

Protean's design is based on the [Ports and Adapters architecture](https://en.wikipedia.org/wiki/Hexagonal_architecture_(software)),
also known as Hexagonal Architecture. The domain talks to each kind of
infrastructure through a fixed contract, so you can swap one technology for
another without changing domain code.

**Ports** are the contracts. Each Port states the operations the application
needs from one kind of infrastructure: a database, a message broker, a cache or
an event store.

**Adapters** connect the application to the outside world. Each adapter
implements one Port for one technology, such as PostgreSQL or Redis, and
translates the Port's operations into that technology's calls.

Protean exposes four ports, with several built-in adapters for each.

## The shape of a port

Every port in Protean has the same three parts:

- **Port:** a `typing.Protocol` that lists the storage or transport operations
  an adapter writes. A Port holds no logic.
- **Capability flags:** a `Flag` enum on which each adapter declares the
  optional operations and guarantees it supports. An optional feature with its
  own methods is a sub-protocol of the Port, and an adapter that declares the
  feature's flag must subclass that sub-protocol.
- **Service:** a framework class in `protean.infra` that wraps one adapter and
  builds the framework's features on the Port's operations. Aggregate loading,
  session handling, retries and cache key ownership live in the services.

An adapter implements only the Port. The service holds each feature once, and
every adapter gets it. If the Port listed the features as well, every adapter
would have to implement or inherit them, and a fix to one feature would need a
change in every adapter.

Application code reaches infrastructure through the services.
`domain.databases[name]`, `domain.brokers[name]`, `domain.caches[name]` and
`domain.event_store` each return a service. A service checks the adapter's
capability flags before it calls an optional operation. When the adapter lacks
the operation, the service falls back to core Port operations, returns an
empty value, or raises `NotSupportedError`, as the service method's docstring
states.

[ADR-0049](../../adr/0049-adapter-ports-as-protocols.md) records this design
and the reasons for it.

## In-Memory Adapters

Every port ships with a **complete in-memory implementation** that is active by
default. These are not stubs or mocks. They implement the full Port (CRUD,
filtering, sorting, stream reads, consumer groups, data reset) using Python
data structures instead of external services. You can develop and test your
whole domain model without any infrastructure running.

Because memory adapters and real adapters implement the same Port, you can
run the **same test suite** in both modes: in-memory for fast development
feedback, and real infrastructure for final validation. Switch with one
flag: `pytest --protean-env memory`. See
[Dual-Mode Testing](../../patterns/dual-mode-testing.md) for the full pattern.

| Port | In-Memory Adapter | Default |
|------|-------------------|---------|
| Database | `memory` | Yes |
| Broker | `inline` | Yes |
| Event Store | `memory` | Yes |
| Cache | `memory` | Yes |

## Database

- **Port:** `protean.port.database.DatabasePort`, with the sub-protocols
  `RawQueryDatabasePort` for raw queries and `SchemaMigrationDatabasePort` for
  schema migrations
- **Services:** `Database`, which `domain.databases[name]` returns, and `DAO`,
  which runs entity operations on one entity class
- **Built-in adapters:** `memory`, `postgresql`, `sqlite`, `mssql`, `mysql`
  and `elasticsearch`

A database adapter has four parts that work together: the database adapter
itself, a DAO, a model and a set of lookups. Each part implements its own
Port. A fifth part, the session, usually comes from the database's own library.

[Write a Database Adapter](../../guides/write-an-adapter/database.md) lists
the members of each Port and the steps to build an adapter.
[Databases](../../reference/adapters/database/index.md) describes the built-in
adapters and their configuration.

### Database adapter

**Port**: `protean.port.database.DatabasePort`

The database adapter is the main part. It holds the configuration and setup
needed to connect to the database. It opens and manages the connections the
application needs, and it implements the behavior specific to its database,
such as connection pooling and transaction management.

Protean wraps the database adapter in the `Database` service. The service
checks the adapter's declared capabilities against the sub-protocols it
subclasses, and creates, clears and drops the database's tables for the
framework.

### Data Access Object (DAO)

**Port**: `protean.port.dao.DAOPort`

The Data Access Object (DAO) holds the details of the database interactions.
It runs CRUD (Create, Read, Update, Delete) operations and queries, and
translates them into SQL or the database's own commands. The rest of the
application never sees those commands.

Each adapter DAO method that touches stored rows takes the session to run in
as its first argument and leaves the session open. Protean wraps the adapter's DAO in its
own `DAO` service. The service converts between entities and models, checks
versions, and tracks the Unit of Work. Outside a Unit of Work, it opens,
commits and closes the session itself.

DAOs and [lookups](#lookups) together provide a query API that works across
adapters.

### Session

The session manages the lifecycle of database transactions. It opens and
closes connections, begins and commits transactions, and releases resources
when the work ends. The Unit of Work uses the session to keep each transaction
intact and to roll it back when an error occurs.

!!!note
    An adapter usually uses the session that its database library provides,
    as-is. For example, the `postgresql` adapter, which runs on `SQLAlchemy`,
    uses (and returns) the
    [sqlalchemy.orm.Session](https://docs.sqlalchemy.org/en/20/orm/session_api.html#sqlalchemy.orm.Session)
    object provided by `SQLAlchemy`.

### Model

**Port**: `protean.port.database.DatabaseModelPort`

The model maps an aggregate or entity to the database's storage. It defines
the structure of the stored data, including fields, relationships and
constraints, and converts between an entity and a stored record. Models are
usually built on a schema library or an ORM (Object-Relational Mapping) package
that maps database tables to Python objects.

An adapter's base model class subclasses `protean.DatabaseModel` and meets
`DatabaseModelPort`. Every ORM package is structured differently, so consult
the existing models for
PostgreSQL
([SQLAlchemy](https://github.com/proteanhq/protean/blob/main/src/protean/adapters/database/sqlalchemy.py))
and Elasticsearch
([Elasticsearch](https://github.com/proteanhq/protean/blob/main/src/protean/adapters/database/elasticsearch.py))
when you build one.

Once an adapter defines its base model, Protean generates the model class for
an aggregate or entity when it needs one. You can supply your own model class
for an entity instead.

### Lookups

**Port**: `protean.port.dao.LookupPort`

A lookup implements one type of filter, such as `exact` or `gte`, for one
database. With lookups, you can run complex queries without writing raw SQL.
The DAO uses lookups to fetch the records that match a filter.

Refer to the section on
[querying](../../guides/change-state/retrieve-aggregates.md#filtering-criteria)
aggregates for examples of lookups. Consult the documentation on your chosen
adapter for more information. An adapter may support extra lookups for queries
specific to its technology.

## Broker

- **Port:** `protean.port.broker.BrokerPort`, with the sub-protocols
  `BlockingReadPort`, `PartitioningPort`, `StreamRetentionPort` and
  `DeadLetterQueuePort`
- **Service:** `Broker`, which `domain.brokers[name]` returns
- **Built-in adapters:** `inline`, `redis` and `redis_pubsub`

A broker adapter publishes messages to streams and reads them back for
consumer groups. The `Broker` service retries an adapter call once after a
connection error, and checks the adapter's capability flags before a call that
needs one.

[Write a Broker Adapter](../../guides/write-an-adapter/broker.md) shows how to
build one. [Brokers](../../reference/adapters/broker/index.md) describes the
built-in adapters.

## Cache

- **Port:** `protean.port.cache.CachePort`, with the sub-protocols
  `CacheTTLPort` and `CachePatternPort`
- **Service:** `Cache`, which `domain.caches[name]` and
  `domain.cache_for(<projection>)` return
- **Built-in adapters:** `memory` and `redis`

A cache adapter stores projections as key-value entries. The `Cache` service
builds every cache key and applies the configured TTL, so an adapter never
builds a key.

[Write a Cache Adapter](../../guides/write-an-adapter/cache.md) shows how to
build one. [Caches](../../reference/adapters/cache/index.md) describes the
built-in adapters.

## Event store

- **Port:** `protean.port.event_store.EventStorePort`
- **Service:** `EventStore`, which `domain.event_store` returns
- **Built-in adapters:** `memory`, `message_db` and `sql`

An event store adapter appends messages to streams and reads them back by
stream position or global position. The `EventStore` service builds the
framework's reads on those operations, such as loading an event-sourced
aggregate from its snapshot and later events. A domain has one event store.

[Write an Event-Store Adapter](../../guides/write-an-adapter/event-store.md)
shows how to build one.
[Event Stores](../../reference/adapters/eventstore/index.md) describes the
built-in adapters.

## Capabilities

Database, broker, cache and event store adapters each declare their
**capabilities** through a `capabilities` property. The property returns a
value of the port's flag enum: `DatabaseCapabilities`, `BrokerCapabilities`,
`CacheCapabilities` or `EventStoreCapabilities`. The flags support three uses:

- **Capability-gated methods:** a service method that needs a capability, such
  as `raw()`, checks the flag first and raises `NotSupportedError` when the
  adapter does not declare it.
- **Automatic test selection:** each port's conformance suite runs only the
  tests for the capabilities an adapter declares.
- **Technology choice:** you compare adapters by the flags each one declares.

To check one capability, test the flag directly with `in`. The default
in-memory event store declares the `CONSISTENT` tier, which checks expected
versions but keeps messages only in process memory:

```python
--8<-- "concepts/ports-and-adapters/001/domain.py:capabilities"
```

Database capabilities are independent of each other, so a database adapter can
declare any combination of them. Broker, cache and event store capabilities
also have named tiers, each a combination of individual flags. See
[Database Capabilities](../../reference/adapters/database/index.md#database-capabilities),
[Broker Capabilities](../../reference/adapters/broker/index.md#broker-capabilities),
[Cache Capabilities](../../reference/adapters/cache/index.md#capabilities)
and [What each event store guarantees](../../reference/adapters/eventstore/index.md#what-each-event-store-guarantees)
for full details.

Each port has a conformance suite that checks an adapter against the
capabilities it declares. The suites live in the Protean repository under
`tests/conformance/<port>/`, and they do not ship in the wheel.
`protean test test-adapter --port <port> --provider <name>` runs one from a
source checkout. [Adapter Conformance Testing](../../reference/testing/conformance.md)
describes the suites and the command's options.

## Adapter registry

Protean finds adapters through Python
[entry points](https://packaging.python.org/en/latest/specifications/entry-points/).
Built-in adapters register under four entry-point groups, one per port:

- `protean.databases` for database adapters
- `protean.brokers` for broker adapters
- `protean.event_stores` for event store adapters
- `protean.caches` for cache adapters

One registry class, `AdapterRegistry` in `protean.infra.registry`, reads all
four groups. A third-party adapter package registers in the same way, so its
adapters are available after `pip install`, with no change to Protean's source
code. The registry checks an adapter class for missing Port members when it
first loads the class.
[Write an Adapter](../../guides/write-an-adapter/index.md) describes the error
it raises and the steps to register an adapter.

## Initialization

Adapters are initialized as part of Domain initialization. Protean creates
the adapters and establishes connections with the underlying infrastructure.

If a connection cannot be established, the Protean initialization procedure
halts immediately and exits with an error message:

```python hl_lines="9"
# fragment
--8<-- "adapters/001/domain.py:full"
```

1. `foobar` database does not exist on port 5444

---

!!! seealso "See also"
    - [Adapter Configuration Reference](../../reference/adapters/index.md): Available adapters and their configuration options.
    - [Configuration Reference](../../reference/configuration/index.md): How to configure adapters in `domain.toml`.
    - [Write a Database Adapter](../../guides/write-an-adapter/database.md): Implement the database Ports and run the database conformance suite.
    - [Write a Broker Adapter](../../guides/write-an-adapter/broker.md): Implement `BrokerPort` and run the broker conformance suite.
    - [Write a Cache Adapter](../../guides/write-an-adapter/cache.md): Implement `CachePort` and run the cache conformance suite.
    - [Write an Event-Store Adapter](../../guides/write-an-adapter/event-store.md): Implement `EventStorePort` and run the event-store conformance suite.
    - [Adapter Conformance Testing](../../reference/testing/conformance.md): Validate that adapters correctly implement their declared capabilities.
