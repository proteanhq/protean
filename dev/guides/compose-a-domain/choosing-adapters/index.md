# Choosing Adapters

DDD CQRS ES

Protean has four infrastructure ports (**Database**, **Broker**, **Event Store**, **Cache**) each with a pluggable adapter. Picking the right adapter for each port is the main infrastructure decision you make when moving from prototype to production.

This guide is decision-oriented: for each port, what's the default, what are your options, and which one should you use for which workload. For the TOML you paste into `domain.toml` to wire them up, see [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md). For the full capability matrix of each adapter, see the [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md).

## Start in memory, switch later

Protean's **memory adapters are complete implementations**. Every port has one, and each memory adapter implements its port and the capabilities it declares. The memory database, for example, does not declare `TRANSACTIONS`, `NATIVE_JSON` or `NATIVE_CLAIM`. Its [capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/memory/#capabilities) list what it supports. The right workflow is:

1. Build your domain against memory adapters (no Docker, no setup).
1. Write your test suite against memory adapters (fast feedback).
1. Switch to production adapters via `domain.toml` when you deploy.

No domain code changes. The only diff is the overlay in `domain.toml`. This is also how [dual-mode testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) runs the same tests against both memory and real infrastructure in CI.

______________________________________________________________________

## Database

The database persists aggregate state. A domain always has a `default` database. When your configuration does not name one, it uses the memory provider. You can register additional named databases for aggregates that you want to store in a different database (search indices, reporting stores).

| Provider        | Best for                                                       | Trade-offs                                                                                                       |
| --------------- | -------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `memory`        | Development, unit tests, prototyping                           | Simulated transactions that hold within one process. Data is lost on process exit.                               |
| `sqlite`        | Local development with real SQL semantics; single-process CLIs | No JSON/array native columns; single-writer only. Good for reproducing schema behavior without running a server. |
| `postgresql`    | Production                                                     | Full relational feature set including `JSON` and `ARRAY`. The default recommendation for most applications.      |
| `elasticsearch` | Search, read-heavy analytics, document-store workloads         | No transactions. Use it for read models, not aggregates whose invariants depend on atomic writes.                |

**Typical production pick: PostgreSQL** for the write side, optionally Elasticsearch as a named database for search-optimized projections:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[databases.search]
provider = "elasticsearch"
database_uri = { hosts = ["${ES_HOST}"] }
```

Then route specific aggregates or projections to the named database:

```
class ProductSearchIndex(Projection, database="search"):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=200, default=None)
    description: str | None = None
```

See the [Database capability matrix](https://docs.proteanhq.com/dev/reference/adapters/database/#provider-capability-matrix) for the exhaustive per-feature breakdown.

______________________________________________________________________

## Broker

The broker carries messages between publishers and subscribers, typically domain events flowing through the outbox to consumers, or external integration messages consumed by subscribers.

| Provider                | Best for                                           | Trade-offs                                                                                                                        |
| ----------------------- | -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `inline`                | Tests, single-process apps, synchronous processing | No durability, no consumer groups, no cross-process fan-out. Perfect for domain + application tests.                              |
| `redis` (Redis Streams) | Production event/command delivery                  | Durable, ordered per stream, consumer groups, acknowledgment + DLQ support. The default production pick.                          |
| `redis_pubsub`          | Simple notification fan-out                        | List-backed queuing without consumer groups. Use when you need best-effort pub/sub without the operational complexity of streams. |

**Typical production pick: Redis Streams** for the default broker, and `redis_pubsub` for auxiliary notification channels if needed:

```
[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"
```

The [outbox pattern](https://docs.proteanhq.com/dev/guides/server/outbox/index.md) is the supported way to publish domain events to brokers. StreamSubscription reads from the outbox via the broker, so Redis Streams (with DLQ support) is the standard choice.

Brokers vs. event stores

Protean uses an **event store** (not a broker) for intra-domain event distribution when event sourcing is enabled. The broker is primarily for **integration**, publishing to partner systems, fan-out to downstream services, consuming external webhooks. See [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md) for how the two fit together.

______________________________________________________________________

## Event Store

The event store durably records domain events in append-only streams. It's only needed when you're using [event sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md), CQRS-only and pure DDD applications don't require one.

| Provider     | Best for                                               | Trade-offs                                                                                                                                                                                                         |
| ------------ | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `memory`     | Development, testing, event-sourcing prototypes        | In-memory only; events vanish on restart.                                                                                                                                                                          |
| `message_db` | Production event sourcing                              | Requires PostgreSQL with the [Message DB](https://github.com/message-db/message-db) extension installed. Durable, ordered, replayable streams.                                                                     |
| `sql`        | Production event sourcing without a database extension | Runs on a SQLite file or PostgreSQL through SQLAlchemy. No consumer groups. On SQLite, one write runs at a time. See [SQL event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md). |

**Typical production pick: Message DB** co-located with your PostgreSQL write database, in a separate database on the same server:

```
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

**Pick `sql` to keep events in your application's database.** Choose it when you run SQLite or PostgreSQL, want durable events, and need no consumer groups. Without a `database_uri`, the store shares the `default` database. Its writes inside a Unit of Work commit with the Unit of Work, and a write outside one commits at once:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[event_store]
provider = "sql"
```

See [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/#sql-sqlite-or-postgresql) for its two modes and for creating its tables in production.

If you're not event-sourcing any aggregates, leave the event store on `memory`. Protean still uses it internally for event-handler delivery in sync mode, but no persistence is needed.

______________________________________________________________________

## Cache

The cache speeds up projection reads. It's optional (projections work fine without a cache) and is most valuable for cache-backed projections that avoid a database round-trip entirely.

| Provider | Best for                         | Trade-offs                                                                             |
| -------- | -------------------------------- | -------------------------------------------------------------------------------------- |
| `memory` | Development, single-process apps | Not shared across processes; bounded by process memory.                                |
| `redis`  | Production, distributed caches   | TTL support, cross-process sharing, persistence optional. The default production pick. |

```
[caches.default]
provider = "redis"
URI = "${REDIS_URL}"
TTL = 300
```

The same Redis instance can host the broker (on DB 0) and cache (on DB 2) in small deployments; isolate them when traffic grows.

______________________________________________________________________

## Typical stacks

A few combinations cover most real-world Protean deployments:

**Local development (framework default):** all memory, no external services. Boot time is instant, the test suite runs in seconds, and everything behaves like production for domain logic.

**Small production (single server):** PostgreSQL + Redis + memory cache. Fits on a single VM, no orchestration needed. Add a cache adapter later when projection load demands it.

**Event-sourced production:** PostgreSQL (aggregates) + Message DB (event store, separate PostgreSQL database) + Redis Streams (outbox to integration consumers) + Redis cache.

**Search-heavy read side:** PostgreSQL (write side) + Elasticsearch (named `search` database for read models) + Redis Streams + Redis cache.

For the TOML that wires these together (including environment variable substitution and overlays) see [Configure for Production: Adapter selection](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/#adapter-selection).

______________________________________________________________________

## Switching adapters without code changes

The main purpose of the port-and-adapter architecture is to make adapter choice a deployment decision that needs no code change. When you switch from `memory` to `postgresql`, you should change exactly one thing: the overlay in `domain.toml`.

```
# Base: memory for dev
[databases.default]
provider = "memory"

# Production overlay: swap in PostgreSQL
[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"
```

If the switch requires code changes, one of three things is probably happening:

- **You used an adapter-specific capability** (e.g. a raw SQL query). Check with `DatabaseCapabilities.RAW_QUERIES in provider.capabilities` and guard capability-dependent code, or choose adapters that share the capability you need.
- **Your tests depend on implementation details** of the memory adapter. Run them against a real adapter (`pytest` without `--protean-env=memory`) to catch this early.
- **You skipped `protean db setup`** after switching. Memory adapters don't need schema setup; relational ones do.

To catch drift between memory and real adapters continuously, add `pytest` in dual-mode to your CI. See [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md).

______________________________________________________________________

## See also

- [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md): TOML patterns, environment overlays, secrets.
- [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md): Complete capability matrices and provider-specific options.
- [Ports & Adapters](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md): Why Protean is structured this way.
- [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md): Running the same suite against memory and real adapters.
- [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md): Reliable event publishing over the broker port.
- [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/index.md): Detailed event store configuration and operations.
- [Write an Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/index.md): Add an adapter to Protean for a port the built-in adapters don't cover.
