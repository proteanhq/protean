# Ports & Adapters Architecture

A core principle of Protean is to keep the domain separate from the underlying infrastructure. Because of this separation, you can write and test your models before you choose any technology, and add the component for that technology when you are ready. This lets you delay your decision on technology until [the last responsible moment](https://blog.codinghorror.com/the-last-responsible-moment/), the latest point at which you can still decide without closing off options.

Protean's design is based on the [Ports and Adapters architecture](<https://en.wikipedia.org/wiki/Hexagonal_architecture_(software)>), also known as Hexagonal Architecture. The domain talks to each kind of infrastructure through a fixed contract, so you can swap one technology for another without changing domain code.

**Ports** are the contracts. Each Port states the operations the application needs from one kind of infrastructure: a database, a message broker, a cache or an event store.

**Adapters** connect the application to the outside world. Each adapter implements one Port for one technology, such as PostgreSQL or Redis, and translates the Port's operations into that technology's calls.

Protean exposes a port for databases, brokers, caches and event stores, with several built-in adapters for each.

## The shape of a port

Every port in Protean has the same parts:

- **Port:** a `typing.Protocol` that lists the storage or transport operations an adapter writes. A Port holds no framework logic. A few members have default bodies that do nothing.
- **Capability flags:** a `Flag` enum on which each adapter declares the optional operations and guarantees it supports. When an optional feature has its own protocol, an adapter class that declares the feature's flag must subclass that protocol. Schema management has no protocol of its own. Its `create_schema` and `drop_schema` methods sit on the database and event store Ports with default bodies.
- **Service:** a framework class in `protean.infra` that wraps one adapter and builds the framework's features on the Port's operations. Aggregate loading, session handling, retries and cache key ownership live in the services.

An adapter implements only the Port. The service holds each feature once, and every adapter uses that one copy. If the Port listed the features as well, every adapter would have to implement or inherit them, and a fix to one feature would need a change in every adapter.

Application code reaches infrastructure through the services. `domain.databases[name]`, `domain.brokers[name]`, `domain.caches[name]` and `domain.event_store` each return a service. The database, broker and cache services check the adapter's capability flags before they call an optional operation. When the adapter lacks the operation, the service falls back to core Port operations, returns an empty value, or raises `NotSupportedError`, as the service method's docstring states. The event store service checks no flags. It passes each call to the adapter, and the adapter enforces its own guarantees, such as the expected version on a write.

[ADR-0049](https://docs.proteanhq.com/dev/adr/0049-adapter-ports-as-protocols/index.md) records this design and the reasons for it.

## In-Memory Adapters

Every port ships with an **in-memory adapter** that is active by default. Each one implements the members its Port requires, using Python data structures instead of external services. An in-memory adapter can declare fewer capability flags than a real adapter. The in-memory event store, for example, declares no consumer groups and raises `NotSupportedError` when a read asks for one. You can develop and test your whole domain model without any infrastructure running.

Because memory adapters and real adapters implement the same Port, you can run the **same test suite** in both modes: in-memory for fast development feedback, and real infrastructure for final validation. Switch with one flag: `pytest --protean-env memory`. See [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) for the full pattern.

| Port        | In-Memory Adapter | Default |
| ----------- | ----------------- | ------- |
| Database    | `memory`          | Yes     |
| Broker      | `inline`          | Yes     |
| Event Store | `memory`          | Yes     |
| Cache       | `memory`          | Yes     |

## Database

- **Port:** `protean.port.database.DatabasePort`, with the sub-protocols `RawQueryDatabasePort` for raw queries and `SchemaMigrationDatabasePort` for schema migrations
- **DAO feature protocols:** `RawQueryDAOPort`, `NativeClaimPort`, `ClaimCandidatesPort`, `BoundedDeletePort` and `InsertIfAbsentPort` in `protean.port.dao`. Each one subclasses `Protocol` directly. A DAO class subclasses the protocol of each of these flags that its database adapter declares: `RAW_QUERIES`, `NATIVE_CLAIM`, `FILTERED_CLAIM_CANDIDATES`, `BOUNDED_DELETE` and `INSERT_IF_ABSENT`. The `DAO` service raises `ConfigurationError` when it is built for a DAO class that does not. It also raises when an adapter declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS`, and the DAO class does not override `claim_savepoint()`.
- **Services:** `Database`, which `domain.databases[name]` returns, and `DAO`, which runs entity operations on one entity class
- **Built-in adapters:** `memory`, `postgresql`, `sqlite`, `mssql`, `mysql` and `elasticsearch`

A database adapter has parts that work together: the database adapter itself, a DAO, a model and a set of lookups. Each part implements its own Port. The session usually comes from the database's own library.

[Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md) lists the members of each Port and the steps to build an adapter. [Databases](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) describes the built-in adapters and their configuration.

### Database adapter

**Port**: `protean.port.database.DatabasePort`

The database adapter is the main part. It holds the configuration and setup needed to connect to the database. It opens and manages the connections the application needs, and it implements the behavior specific to its database, such as connection pooling and transaction management.

Protean wraps the database adapter in the `Database` service. The service checks the adapter's declared capabilities against the sub-protocols it subclasses. It forwards the framework's calls to create, clear and drop the database's tables to the adapter. The domain's `setup_database`, `truncate_database` and `drop_database` skip the service of a database whose configuration sets `managed = false`.

### Data Access Object (DAO)

**Port**: `protean.port.dao.DAOPort`

The Data Access Object (DAO) holds the details of the database interactions. It runs CRUD (Create, Read, Update, Delete) operations and queries, and translates them into SQL or the database's own commands. The rest of the application never sees those commands.

Each adapter DAO method that touches stored rows takes the session to run in as its first argument and leaves the session open. Protean wraps the adapter's DAO in its own `DAO` service. The service converts between entities and models, checks versions, and tracks the Unit of Work. Outside a Unit of Work, it opens, commits and closes the session itself.

DAOs and [lookups](#lookups) together provide a query API that works across adapters.

### Session

**Port**: `protean.port.database.SessionProtocol`

The session manages the lifecycle of database transactions. It opens and closes connections, begins and commits transactions, and releases resources when the work ends. The Unit of Work uses the session to keep each transaction intact and to roll it back when an error occurs.

Note

An adapter usually uses the session that its database library provides, as-is. For example, the `postgresql` adapter, which runs on `SQLAlchemy`, returns a `SQLAlchemy` [scoped_session](https://docs.sqlalchemy.org/en/20/orm/contextual.html#sqlalchemy.orm.scoped_session) registry, which hands out a [sqlalchemy.orm.Session](https://docs.sqlalchemy.org/en/20/orm/session_api.html#sqlalchemy.orm.Session) per thread.

### Model

**Port**: `protean.port.database.DatabaseModelPort`

The model maps an aggregate or entity to the database's storage. It defines the structure of the stored data, including fields, relationships and constraints, and converts between an entity and a stored record. Models are usually built on a schema library or an ORM (Object-Relational Mapping) package that maps database tables to Python objects.

An adapter's base model class subclasses `protean.DatabaseModel` and meets `DatabaseModelPort`. Every ORM package is structured differently, so consult the existing models for PostgreSQL ([SQLAlchemy](https://github.com/proteanhq/protean/blob/main/src/protean/adapters/database/sqlalchemy.py)) and Elasticsearch ([Elasticsearch](https://github.com/proteanhq/protean/blob/main/src/protean/adapters/database/elasticsearch.py)) when you build one.

Once an adapter defines its base model, Protean generates the model class for an aggregate or entity when it needs one. You can supply your own model class for an entity instead.

### Lookups

**Port**: `protean.port.dao.LookupPort`

A lookup implements one type of filter, such as `exact` or `gte`, for one database. With lookups, you can run complex queries without writing raw SQL. The DAO uses lookups to fetch the records that match a filter.

Refer to the section on [querying](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#filtering-criteria) aggregates for examples of lookups. Consult the documentation on your chosen adapter for more information. An adapter may support extra lookups for queries specific to its technology.

## Broker

- **Port:** `protean.port.broker.BrokerPort`, with the sub-protocols `BlockingReadPort`, `PartitioningPort`, `StreamRetentionPort` and `DeadLetterQueuePort`
- **Service:** `Broker`, which `domain.brokers[name]` returns
- **Built-in adapters:** `inline`, `redis` and `redis_pubsub`

A broker adapter publishes messages to streams and reads them back for consumer groups. After an error whose message names a connection problem, the `Broker` service asks the adapter to reconnect. When the reconnect succeeds, the service runs the publish, read, `ack` or `nack` call once more. When the reconnect fails, the service raises the original error. The service checks the adapter's capability flags before a call that needs one.

[Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md) shows how to build one. [Brokers](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) describes the built-in adapters.

## Cache

- **Port:** `protean.port.cache.CachePort`, with the sub-protocols `CacheTTLPort` and `CachePatternPort`
- **Service:** `Cache`, which `domain.caches[name]` and `domain.cache_for(<projection>)` return
- **Built-in adapters:** `memory` and `redis`

A cache adapter stores projections as key-value entries. The `Cache` service builds every cache key, so an adapter never builds a key. When the adapter declares the `TTL` flag, the service also applies the configured TTL.

[Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md) shows how to build one. [Caches](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md) describes the built-in adapters.

## Event store

- **Port:** `protean.port.event_store.EventStorePort`
- **Service:** `EventStore`, which `domain.event_store` returns
- **Built-in adapters:** `memory`, `message_db` and `sql`

An event store adapter appends messages to streams and reads them back by stream position or global position. The `EventStore` service builds the framework's reads on those operations, such as loading an event-sourced aggregate from its snapshot and later events. A domain has one event store.

[Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) shows how to build one. [Event Stores](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) describes the built-in adapters.

## Capabilities

Database, broker, cache and event store adapters each declare their **capabilities** through a `capabilities` property. The property returns a value of the port's flag enum: `DatabaseCapabilities`, `BrokerCapabilities`, `CacheCapabilities` or `EventStoreCapabilities`. The flags support these uses:

- **Capability-gated methods:** a service method that needs a capability, such as `raw()`, checks the flag first and raises `NotSupportedError` when the adapter does not declare it.
- **Automatic test selection:** each port's conformance suite runs only the tests for the capabilities an adapter declares.
- **Technology choice:** you compare adapters by the flags each one declares.

To check one capability, test the flag directly with `in`. The default in-memory event store declares the `CONSISTENT` tier, which checks expected versions but keeps messages only in process memory:

```
from protean import Domain
from protean.port.event_store import EventStoreCapabilities

domain = Domain(name="Ordering")
domain.init(traverse=False)

capabilities = domain.event_store.capabilities

checks_versions = EventStoreCapabilities.EXPECTED_VERSION in capabilities  # True
survives_restart = EventStoreCapabilities.DURABLE in capabilities  # False
```

A database adapter can declare any combination of the database flags. `DatabaseCapabilities` also defines named sets, such as `BASIC_STORAGE` and `RELATIONAL`. Broker, cache and event store capabilities have named tiers, each a combination of individual flags. See [Database Capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities), [Broker Capabilities](https://docs.proteanhq.com/dev/reference/adapters/broker/#broker-capabilities), [Cache Capabilities](https://docs.proteanhq.com/dev/reference/adapters/cache/#capabilities) and [What each event store guarantees](https://docs.proteanhq.com/dev/reference/adapters/eventstore/#what-each-event-store-guarantees) for full details.

Each port has a conformance suite that checks an adapter against the capabilities it declares. The suites live in the Protean repository under `tests/conformance/<port>/`, and they do not ship in the wheel. `protean test test-adapter --port <port> --provider <name>` runs one from a source checkout. [Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md) describes the suites and the command's options.

## Choice of adapter

These questions decide which adapter fits a port:

- **Restart:** must the data still be there after the process exits? An in-memory adapter keeps its data in the process and loses it at exit.
- **Sharing:** does more than one process use the data? A web application and `protean server` are two processes, and each has its own copy of an in-memory adapter.
- **Transactions:** must several writes succeed or fail together?
- **Operations:** can you run and maintain another service? If you cannot, pick an adapter that keeps its data in memory, in a file or in a database you already run.

**Database:** transactions come first. An aggregate and its entities are saved together, so they need a database that commits all the rows or none. A projection can use a database without transactions, because you can rebuild it from events. Sharing comes next: some databases let only one process write at a time.

**Broker:** sharing comes first, because a message often leaves the process that published it. The next question is whether you can lose a message. A broker with acknowledgement keeps a message until a consumer confirms it, and delivers the message again after a failure. A broker without acknowledgement can lose a message when a consumer crashes.

**Event store:** restart and sharing both matter, and for more than event-sourced aggregates. When the Unit of Work commits, it appends the events raised on each aggregate saved with its repository's `add()`, whatever way the aggregate is stored. Event-sourced aggregates and process managers load their state from the event store. A projection rebuild reads the events again. With the default [subscription type](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md), `protean server` also reads new events and commands from the event store. A server in its own process therefore needs a store that the web application shares.

**Cache:** sharing decides. Protean caches a projection only when the projection names a cache. When `protean server` writes that projection and a web application reads it, both need the same cache.

These combinations answer the questions for common deployments:

- **Local development:** the in-memory adapter on every port. Set `event_processing`, `command_processing` and `message_processing` to `"sync"`, so that handlers and subscribers run in the process that holds the data.
- **Single server:** PostgreSQL for the database, Redis Streams for the broker, and the SQL event store in the same PostgreSQL database. Keep projections in PostgreSQL. With the memory cache, each process has its own cache entries, so move to the Redis cache before you cache a projection that two processes use.
- **Event-sourced aggregates:** PostgreSQL for projections and for the aggregates that store their current state, Message DB in a separate PostgreSQL database, Redis Streams, and the Redis cache.
- **Search-heavy reads:** PostgreSQL for aggregates, Elasticsearch for the projections you search, the SQL event store in the same PostgreSQL database, Redis Streams, and the Redis cache.

In the combinations with Redis Streams, the broker carries the messages that your code publishes to it. It carries domain events only after you [enable the outbox](https://docs.proteanhq.com/dev/guides/server/outbox/#enable-the-outbox). To send events to other systems, also [dispatch them to an external broker](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md).

[Choosing Adapters](https://docs.proteanhq.com/dev/guides/compose-a-domain/choosing-adapters/index.md) gives the configuration for each pick. [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists every built-in adapter.

## Adapter registry

Protean finds adapters through Python [entry points](https://packaging.python.org/en/latest/specifications/entry-points/). Built-in adapters register under one entry-point group per port:

- `protean.databases` for database adapters
- `protean.brokers` for broker adapters
- `protean.event_stores` for event store adapters
- `protean.caches` for cache adapters

`protean.infra.registry` holds one instance of the `AdapterRegistry` class per group, and each instance reads its own group. A third-party adapter package registers in the same way, so its adapters are available after `pip install`, with no change to Protean's source code. Each time the registry loads an adapter class, it raises `ConfigurationError` when a class that subclasses the Port leaves a member abstract. It does not check that the class subclasses the Port. [Write an Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/index.md) describes the error it raises and the steps to register an adapter.

## Composition root

The `Domain` is the composition root of an application: the one place that connects each port to an adapter. It reads the configuration and creates the adapters that the configuration names. Aggregates, entities and handlers name no adapter, so a change of adapter stays in the configuration.

An application composes its domain once, at startup, before it handles a request or a task:

1. It creates the `Domain` and declares the domain's elements.
1. It calls `domain.init()`, which registers and checks the elements and creates the adapters.
1. It pushes a domain context for each request or task.

The first two steps run once because each call to `init()` creates the database, event store and cache adapters anew. A second call connects to each database again. An in-memory database, event store or cache starts empty after it, so the data saved before the call is gone. `init()` keeps a broker whose configuration is unchanged.

The third step repeats because a domain context belongs to one request or task. While the context is active, `current_domain` returns the domain, and `g` holds data that lasts as long as the context. The context opens no transaction. The [Unit of Work](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#a-unit-of-work-commits-the-changes-together) does that.

Prefer the integration for your web framework, such as the FastAPI middleware or Flask's request hooks, over pushing the context by hand in each view. The integration pops the context even when a request fails.

[When to Compose](https://docs.proteanhq.com/dev/guides/compose-a-domain/when-to-compose/index.md) shows these steps in FastAPI, Flask, a script and the Protean server.

## Initialization

Adapters are initialized as part of Domain initialization. Protean creates the adapters and establishes connections with the underlying infrastructure.

If a connection cannot be established, the Protean initialization procedure halts immediately and exits with an error message:

```
# fragment
from protean import Domain

domain = Domain()

# Non-existent database
domain.config["databases"]["default"] = {
    "provider": "postgresql",
    "database_uri": "postgresql://postgres:postgres@localhost:5444/foobar",  # (1)
}

domain.init()

# Output
#
# protean.exceptions.ConfigurationError:
# Could not connect to database at postgresql://postgres:postgres@localhost:5444/foobar
```

1. `foobar` database does not exist on port 5444

______________________________________________________________________

See also

- [Adapter Configuration Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md): Available adapters and their configuration options.
- [Configuration Reference](https://docs.proteanhq.com/dev/reference/configuration/index.md): How to configure adapters in `domain.toml`.
- [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md): Implement the database Ports and run the database conformance suite.
- [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md): Implement `BrokerPort` and run the broker conformance suite.
- [Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md): Implement `CachePort` and run the cache conformance suite.
- [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md): Implement `EventStorePort` and run the event-store conformance suite.
- [Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md): Validate that adapters correctly implement their declared capabilities.
