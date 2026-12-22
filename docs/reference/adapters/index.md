# Adapters

Protean provides adapters for four infrastructure ports. Each port ships with
an in-memory adapter that is active by default. Every other adapter needs a
package extra, installed with `pip install "protean[<extra>]"`.

For an understanding of the ports and adapters architecture and how it fits
into Protean's design, see
[Ports & Adapters](../../concepts/ports-and-adapters/index.md).

## Database

The [Database port](./database/index.md) defines the interface for interacting
with persistent storage systems. It abstracts the underlying database
technology, allowing Protean to support various databases without changing the
core application logic.

Each provider declares its [capabilities](./database/index.md#database-capabilities),
enabling capability-gated methods and automatic test selection.

Current implementations:

- [Memory](./database/memory.md): The default in-memory provider, with no external dependencies.
- [SQLite](./database/sqlite.md): A file-based relational provider. Extra: `sqlite`.
- [PostgreSQL](./database/postgresql.md): A full-capability relational provider. Extra: `postgresql`, or `postgresql-psycopg2` for the psycopg2 driver.
- [MySQL](./database/mysql.md): MySQL and MariaDB, over SQLAlchemy and PyMySQL. Extra: `mysql`.
- [MSSQL](./database/mssql.md): Microsoft SQL Server, over SQLAlchemy and pyodbc. Extra: `mssql`.
- [Elasticsearch](./database/elasticsearch.md): A document store for search and analytics. Extra: `elasticsearch`.

Learn more:

- [Database capabilities](./database/index.md#database-capabilities): What each provider can do.
- [Write a Database Adapter](../../guides/write-an-adapter/database.md): Writing your own.

## Broker

The [Broker port](./broker/index.md) defines the interface for message brokers
and pub/sub systems. It carries messages between different parts of the
ecosystem, so those parts can process messages asynchronously and stay
decoupled from each other.

!!!note
    Protean internally uses an Event Store that acts both as an event
    storage mechanism as well as a message delivery mechanism within a
    Protean-based application. Brokers are more focused on integration with
    other systems.

Current Implementations:

- [Inline](./broker/inline.md): In-memory broker for development and testing.
- [Redis Streams](./broker/redis.md): Durable message streaming with consumer groups. Extra: `redis`.
- [Redis PubSub](./broker/redis-pubsub.md): Queuing on Redis Lists, with [at-most-once delivery](../guarantees.md#broker-exceptions). A crash loses every unprocessed message in the batch a consumer read. Extra: `redis`.

Learn more:

- [Broker Capabilities](./broker/index.md#broker-capabilities): Understanding what each broker can do
- [Write a Broker Adapter](../../guides/write-an-adapter/broker.md): Create your own broker adapter

## Cache

The [Cache port](./cache/index.md) defines the interface for interacting with
caching systems. It exposes APIs that store projection data temporarily and
read it back. The application then reads the database less often, which
improves its performance.

Current Implementations:

- Memory: Default in-memory cache, with no external dependencies.
- [Redis](./cache/redis.md): Persistent distributed cache with TTL support. Extra: `redis`.

## Event Store

The [Event Store](./eventstore/index.md) port defines the interface for event
sourcing and event store systems. It stores and reads back events, which are
the fundamental units of change in event-driven architectures. This port
ensures that all state changes are recorded as a sequence of events, providing
a complete audit trail and enabling features like
event replay and temporal queries.

Current Implementations:

- Memory: Default in-memory event store, with no external dependencies.
- [Message DB](./eventstore/message-db.md): An event store on PostgreSQL with the Message DB extension. Extra: `message-db`.
- [SQL](./eventstore/sql.md): An event store on a SQLite file or PostgreSQL, with no database extension. Extra: `sqlite` or `postgresql`. Its design record, [ADR-0048](../../adr/0048-sql-event-store.md), has the status Proposed.

---

!!!tip "Build your own"
    All adapter types support third-party extensions via Python entry points.
    [Write an Adapter](../../guides/write-an-adapter/index.md) has a guide for
    each port, from the adapter class to the conformance run.
