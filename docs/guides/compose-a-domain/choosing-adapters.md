# Choosing Adapters

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to pick a database, a broker, an event store and a cache for your
domain, and how to switch from one to another. To learn what decides the choice
for each port, see
[Choice of adapter](../../concepts/ports-and-adapters/index.md#choice-of-adapter).

The [Adapters Reference](../../reference/adapters/index.md) lists every built-in
adapter. [Configure for Production](./production-configuration.md) shows how to
structure `domain.toml`.

## Start with the memory adapters

1. Build your domain on the memory adapters. A new domain uses them without any
   configuration.
2. Run handlers and subscribers in the process that holds the data:

    ```toml
    event_processing = "sync"
    command_processing = "sync"
    message_processing = "sync"
    ```

    Each setting defaults to `"async"`, which leaves the work to `protean server`. A
    separate server process cannot read the memory adapters of your application.

3. Write your test suite against the memory adapters.
4. Name the production adapters in `domain.toml` when you deploy.

[Dual-Mode Testing](../testing/fixtures-and-patterns.md#dual-mode-testing) shows how to run the
same tests on the memory adapters and on real infrastructure.

## Pick a database

- When one process uses the database, and you can lose the data at exit, stay on
  `memory`.
- When one process uses the database, and the data must survive a restart, you can set
  `provider = "sqlite"` and name a file in
  [`database_uri`](../../reference/adapters/database/sqlite.md#configuration). SQLite
  needs no database server.
- When more than one process uses the database, set `provider = "postgresql"`. If you
  already run MySQL, MariaDB or Microsoft SQL Server, use its provider from the
  [database reference](../../reference/adapters/database/index.md#available-providers).
- When you need full-text search, add Elasticsearch as a second, named database
  for projections. Keep your aggregates in a database with transactions.

This configuration uses PostgreSQL as the `default` database and Elasticsearch as
a database named `search`:

```toml
--8<-- "guides/compose-a-domain/choosing-adapters/production.toml"
```

Name the database on each element that you want to store there:

```python
--8<-- "guides/compose-a-domain/choosing-adapters/001/domain.py:named-database"
```

The [provider capability matrix](../../reference/adapters/database/index.md#provider-capability-matrix)
shows what each provider supports.

## Pick a broker

- When publishers and subscribers run in one process, and you can lose messages at
  exit, stay on `inline`. Set `message_processing = "sync"`, so that subscribers run
  in that process.
- When messages cross processes, or must survive a restart, set
  `provider = "redis"`. This broker uses Redis Streams.
- When you can lose a message, such as a notification, you can add a named broker
  with `provider = "redis_pubsub"`. It delivers each message
  [at most once](../../reference/guarantees.md#broker-exceptions).

```toml
[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"
```

To send domain events through the broker, [enable the outbox](../server/outbox.md#enable-the-outbox).

The [broker reference](../../reference/adapters/broker/index.md#broker-capabilities)
shows what each broker supports.

## Pick an event store

When you save an aggregate with its repository's `add()`, the commit of the Unit of Work
writes the events you raised on it to the event store. This includes the events of
aggregates that are not event-sourced. Stay on `memory` when one process runs the
whole application and you can lose the events at exit. Set `event_processing` and
`command_processing` to `"sync"`, so that handlers run in that process.

Pick a durable event store when any of these is true:

- The domain has an event-sourced aggregate or a process manager.
- `protean server` runs as a separate process and reads from the event store, as it
  does with the default
  [subscription type](../../reference/server/subscription-types.md).
- You want to [rebuild projections](../consume-state/rebuild-projections.md) from
  past events.

When your `default` database is SQLite or PostgreSQL, set `provider = "sql"` to
keep the events in that database:

```toml
--8<-- "guides/compose-a-domain/choosing-adapters/sql_event_store.toml"
```

[Event Store Setup](../change-state/event-store-setup.md#sql-sqlite-or-postgresql)
shows how to create its tables, and how to give it a database of its own.

When your `default` database is another one, such as MySQL, MariaDB or Microsoft SQL
Server, give the `sql` store its own `database_uri`. The URI names a SQLite file or a
PostgreSQL database.

When you can install the [Message DB](https://github.com/message-db/message-db)
extension in PostgreSQL, you can set `provider = "message_db"` instead. Pick it when
your own code splits a category between the members of a consumer group, because
the `sql` store has no consumer groups. Message DB can run in a separate database
on the server that holds your application's database:

```toml
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

The [event store reference](../../reference/adapters/eventstore/index.md#what-each-event-store-guarantees)
shows what each store guarantees.

## Pick a cache

Pick a cache when a [projection](../consume-state/projections.md) names one with
`cache=`. Protean keeps every other projection in a database.

- When one process writes and reads the projection, stay on `memory`.
- When more than one process uses the projection, set `provider = "redis"`, so that
  every process sees the same entries. Several web workers are separate processes, and
  so are a web application and `protean server`.

```toml
[caches.default]
provider = "redis"
URI = "${REDIS_CACHE_URL}"
TTL = 300
```

A projection in a cache has no copy in a database. Its record is gone when the `TTL`
ends, 300 seconds after the write in this example. The memory cache also has a `TTL` of
300 seconds by default.

One Redis server can hold both the broker and the cache. Give each its own
database number in the `URI`, such as `redis://localhost:6379/0` for the broker and
`redis://localhost:6379/2` for the cache. Clearing the cache removes every key in
its Redis database. When traffic grows, give the broker and the cache separate Redis
servers.

The [cache reference](../../reference/adapters/cache/index.md) lists the options and
what each cache supports.

## Switch adapters in `domain.toml`

1. Add an overlay that names the new adapter:

    ```toml
    # Base: memory for development
    [databases.default]
    provider = "memory"

    # Production overlay: PostgreSQL
    [production.databases.default]
    provider = "postgresql"
    database_uri = "${DATABASE_URL}"
    ```

2. When you run `protean server` with the overlay, set `event_processing`,
   `command_processing` and `message_processing` to `"async"` under `[production]`.
3. Set `PROTEAN_ENV` to the name of the overlay, here `production`.
4. In development and tests, run
   [`protean db setup`](../../reference/cli/data/database.md#protean-db-setup). It
   creates the missing tables of each managed SQL database and of the `sql` event
   store. It also creates the missing indexes of each managed Elasticsearch database.
   Every database is managed unless its configuration sets `managed = false`.
5. In production, apply [schema migrations](./schema-migrations.md) to every
   managed SQL database.
6. In production, when the `sql` event store has its own `database_uri`, create its
   tables as
   [Event Store Setup](../change-state/event-store-setup.md#sql-sqlite-or-postgresql)
   shows.
7. In production, when you use Elasticsearch, run `protean db setup` last to create the
   indexes of each managed Elasticsearch database. The command also creates every
   missing table in a managed SQL database, so the migrations must run first.

## Fix a switch that needs code changes

- When your code calls a feature that the new adapter lacks, such as a raw SQL
  query, check for the capability first. For raw queries, the check is
  `DatabaseCapabilities.RAW_QUERIES in provider.capabilities`. You can also pick
  an adapter that
  [declares the capability](../../reference/adapters/database/index.md#provider-capability-matrix).
- When a test passes only on the memory adapter, run it against the real one. Name
  an overlay that configures the real adapter, as in
  `pytest --protean-env=<overlay>`. Without the option, pytest uses the
  `PROTEAN_ENV` set in your shell, or the `test` overlay.

To find these differences before a deployment, run the test suite in both modes
[in CI](../testing/fixtures-and-patterns.md#add-a-ci-fast-lane).

## See also

- [Configure for Production](./production-configuration.md): TOML patterns, environment overlays, secrets.
- [Adapters Reference](../../reference/adapters/index.md): Every built-in adapter, with its capabilities and options.
- [Ports & Adapters](../../concepts/ports-and-adapters/index.md): Why Protean is structured this way.
- [Dual-Mode Testing](../../patterns/dual-mode-testing.md): Why to run the same suite against memory and real adapters.
- [Using the Outbox](../server/outbox.md): Reliable event publishing over the broker port.
- [Event Store Setup](../change-state/event-store-setup.md): Detailed event store configuration and operations.
- [Write an Adapter](../write-an-adapter/index.md): Add an adapter to Protean for a port the built-in adapters don't cover.
