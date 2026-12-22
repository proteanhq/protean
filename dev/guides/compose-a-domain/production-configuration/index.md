# Configure for Production

DDD CQRS ES

Here is how to structure `domain.toml` for more than one environment, switch between in-memory and real adapters, and keep secrets in environment variables.

______________________________________________________________________

## Environment overlays

Protean uses the `PROTEAN_ENV` environment variable to select a configuration overlay. Overlays are TOML sections that deeply merge into the base configuration, overriding only the keys they specify.

```
# domain.toml

# Base configuration (recommended development overrides)
# Framework defaults are event_processing="async", command_processing="async"
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "memory"

[brokers.default]
provider = "inline"

[event_store]
provider = "memory"

# --- Production overlay: PROTEAN_ENV=production ---
[production]
event_processing = "async"
command_processing = "async"

[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[production.brokers.default]
provider = "redis"
URI = "${REDIS_URL}"

[production.event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"

# --- Test overlay: PROTEAN_ENV=test (pytest default) ---
[test]
event_processing = "sync"
command_processing = "sync"
```

Run with a specific environment:

```
# Development (base config, in-memory)
protean server --domain=my_domain

# Production
PROTEAN_ENV=production protean server --domain=my_domain

# Tests use PROTEAN_ENV=test automatically via Protean's pytest plugin,
# unless PROTEAN_ENV is already set in the shell
pytest
```

______________________________________________________________________

## Environment variable substitution

Use `${VAR_NAME}` syntax in TOML values. Provide a default with `${VAR_NAME|default_value}`:

```
[production.databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://localhost:5432/myapp}"

[production.caches.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/2}"
TTL = 300
```

Protean raises `ConfigurationError` at startup if a required variable is missing and no default is provided.

______________________________________________________________________

## Adapter selection

### Databases

```
# In-memory (default, no external dependencies)
[databases.default]
provider = "memory"
```

```
# PostgreSQL
[databases.default]
provider = "postgresql"
database_uri = "postgresql://user:pass@host:5432/db"
```

```
# SQLite
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///path/to/db.sqlite3"
```

```
# Elasticsearch
[databases.default]
provider = "elasticsearch"
database_uri = { hosts = ["localhost"] }
```

### Brokers

```
# Inline (synchronous, no external service)
[brokers.default]
provider = "inline"
```

```
# Redis Streams (ordered, consumer groups, DLQ support)
[brokers.default]
provider = "redis"
URI = "redis://localhost:6379/0"
```

```
# Redis Pub/Sub (simple fan-out)
[brokers.default]
provider = "redis_pubsub"
URI = "redis://localhost:6379/0"
```

### Event stores

```
# In-memory (default)
[event_store]
provider = "memory"
```

```
# Message DB (production, requires PostgreSQL + Message DB extension)
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

### Caches

```
# In-memory (default)
[caches.default]
provider = "memory"
```

```
# Redis
[caches.default]
provider = "redis"
URI = "redis://localhost:6379/2"
TTL = 300
```

______________________________________________________________________

## Multiple databases

Register adapters under named keys to use different providers for different aggregates:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[databases.analytics]
provider = "elasticsearch"
database_uri = { hosts = ["${ES_HOST|localhost}"] }
```

Then associate elements with specific databases in your domain:

```
class ProductSearch(Aggregate, database="analytics"): ...
```

______________________________________________________________________

## Dual-mode testing

Define a `[memory]` overlay so the same test suite runs against both in-memory and real adapters:

```
# Fast tests: PROTEAN_ENV=memory
[memory]
event_processing = "sync"
command_processing = "sync"

[memory.databases.default]
provider = "memory"

[memory.brokers.default]
provider = "inline"

[memory.event_store]
provider = "memory"
```

Switch from the command line:

```
# PROTEAN_ENV=memory: in-memory adapters, no Docker
pytest --protean-env memory

# PROTEAN_ENV=test: base configuration plus the [test] overlay
pytest
```

With the `domain.toml` above, plain `pytest` also runs on the memory database, the inline broker and the memory event store. The base configuration names those adapters, and the `[test]` overlay changes no provider. To run plain `pytest` against real adapters with this file, name them in the `[test]` overlay. [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/#2-environment-overlays-in-domaintoml) shows a configuration that names real adapters in the base and points `[test]` at a separate database.

The plugin sets `PROTEAN_ENV` only when it is unset, so a value already set in your shell wins over `--protean-env` and over its `test` default. Run `unset PROTEAN_ENV` before `pytest --protean-env`.

See [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) for the complete setup and CI configuration.

______________________________________________________________________

## Production checklist

- [ ] Set `PROTEAN_ENV=production` in your deployment environment
- [ ] Configure real database, broker, event store, and cache providers
- [ ] Use environment variables for all connection strings and secrets
- [ ] Set `event_processing = "async"` and `command_processing = "async"`
- [ ] Create and change tables with schema migrations, as [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md) shows. `protean db setup` never changes a table that exists. Elasticsearch has no migrations. `protean db setup` creates its indexes, but it acts on every provider, so run it only after `protean db upgrade` has run for every SQL provider.
- [ ] Configure server subscription type and worker count

For deployment patterns, see [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md).

______________________________________________________________________

See also

- [Configuration Reference](https://docs.proteanhq.com/dev/reference/configuration/index.md): Full list of all configuration parameters.
- [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md): Provider-specific options and capabilities.
- [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Subscription profiles and handler settings.
