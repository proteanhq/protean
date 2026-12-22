# Adapters

Protean provides adapters for four infrastructure ports. Each port ships with an in-memory adapter that is active by default. Every other adapter needs a package extra, installed with `pip install "protean[<extra>]"`.

For an understanding of the ports and adapters architecture and how it fits into Protean's design, see [Ports & Adapters](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md).

## Database

The [Database port](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) defines the interface for interacting with persistent storage systems. It abstracts the underlying database technology, allowing Protean to support various databases without changing the core application logic.

Each provider declares its [capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities), enabling capability-gated methods and automatic test selection.

Current implementations:

- [Memory](https://docs.proteanhq.com/dev/reference/adapters/database/memory/index.md): The default in-memory provider, with no external dependencies.
- [SQLite](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md): A file-based relational provider. Extra: `sqlite`.
- [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md): A full-capability relational provider. Extra: `postgresql`, or `postgresql-psycopg2` for the psycopg2 driver.
- [MySQL](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/index.md): MySQL and MariaDB, over SQLAlchemy and PyMySQL. Extra: `mysql`.
- [MSSQL](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/index.md): Microsoft SQL Server, over SQLAlchemy and pyodbc. Extra: `mssql`.
- [Elasticsearch](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md): A document store for search and analytics. Extra: `elasticsearch`.

Learn more:

- [Database capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities): What each provider can do.
- [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md): Writing your own.

## Broker

The [Broker port](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) defines the interface for message brokers and pub/sub systems. It carries messages between different parts of the ecosystem, so those parts can process messages asynchronously and stay decoupled from each other.

Note

Protean internally uses an Event Store that acts both as an event storage mechanism as well as a message delivery mechanism within a Protean-based application. Brokers are more focused on integration with other systems.

Current Implementations:

- [Inline](https://docs.proteanhq.com/dev/reference/adapters/broker/inline/index.md): In-memory broker for development and testing.
- [Redis Streams](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/index.md): Durable message streaming with consumer groups. Extra: `redis`.
- [Redis PubSub](https://docs.proteanhq.com/dev/reference/adapters/broker/redis-pubsub/index.md): Queuing on Redis Lists, with [at-most-once delivery](https://docs.proteanhq.com/dev/reference/guarantees/#broker-exceptions). A crash loses every unprocessed message in the batch a consumer read. Extra: `redis`.

Learn more:

- [Broker Capabilities](https://docs.proteanhq.com/dev/reference/adapters/broker/#broker-capabilities): Understanding what each broker can do
- [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md): Create your own broker adapter

## Cache

The [Cache port](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md) defines the interface for interacting with caching systems. It exposes APIs that store projection data temporarily and read it back. The application then reads the database less often, which improves its performance.

Current Implementations:

- Memory: Default in-memory cache, with no external dependencies.
- [Redis](https://docs.proteanhq.com/dev/reference/adapters/cache/redis/index.md): Persistent distributed cache with TTL support. Extra: `redis`.

## Event Store

The [Event Store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) port defines the interface for event sourcing and event store systems. It stores and reads back events, which are the fundamental units of change in event-driven architectures. This port ensures that all state changes are recorded as a sequence of events, providing a complete audit trail and enabling features like event replay and temporal queries.

Current Implementations:

- Memory: Default in-memory event store, with no external dependencies.
- [Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md): An event store on PostgreSQL with the Message DB extension. Extra: `message-db`.
- [SQL](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md): An event store on a SQLite file or PostgreSQL, with no database extension. Extra: `sqlite` or `postgresql`. Its design record, [ADR-0048](https://docs.proteanhq.com/dev/adr/0048-sql-event-store/index.md), has the status Proposed.

______________________________________________________________________

Build your own

All adapter types support third-party extensions via Python entry points. [Write an Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/index.md) has a guide for each port, from the adapter class to the conformance run.
